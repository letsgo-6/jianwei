"""LLM 统一网关（唯一网络请求出口，实现四档结构化输出降级、缓存、成本审计与脱敏检查）。"""

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError
from app.llm.cache import LLMCache, make_cache_key
from app.llm.cost import calculate_cost
from app.llm.interfaces import (
    LLMMessage,
    LLMProvider,
    ProviderRateLimitError,
    ProviderResponse,
    ProviderTransientError,
    StructuredOutputError,
    StructuredResult,
    TextResult,
    TokenUsage,
)
from app.llm.providers.mock import MockLLMProvider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider
from app.llm.retry import AdaptiveConcurrency, TokenBucketRateLimiter, run_with_retry
from app.models.job import LLMCall
from app.privacy.boundary import assert_no_unredacted_pii, build_connectivity_probe_text
from app.schemas.privacy import (
    LLMConnectionTestRequest,
    LLMConnectionTestResponse,
    LLMModelProbeResult,
    ModelPricing,
    ModelRoutingConfig,
)

TModel = TypeVar("TModel", bound=BaseModel)


def extract_first_json_object(text: str) -> str | None:
    """从纯文本或 Markdown 包裹输出中提取首个平衡的 {...} JSON 对象子串。"""
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return None


class LLMGateway:
    """统一 LLM 调用网关。"""

    def __init__(
        self,
        *,
        provider: LLMProvider | None = None,
        routing: ModelRoutingConfig | None = None,
        pricing: dict[str, ModelPricing] | None = None,
        cache: LLMCache | None = None,
        session_factory: sessionmaker[Session] | None = None,
        rate_limiter: TokenBucketRateLimiter | None = None,
        concurrency: AdaptiveConcurrency | None = None,
        retry_delays: tuple[float, ...] = (1.0, 4.0, 9.0),
        privacy_check: bool = True,
        buffer_audit_calls: bool = False,
    ) -> None:
        self.routing = routing or ModelRoutingConfig()
        self.pricing = pricing
        self.session_factory = session_factory
        self.retry_delays = retry_delays
        self.privacy_check = privacy_check
        self.buffer_audit_calls = buffer_audit_calls
        self._audit_lock = threading.Lock()
        self._pending_audit_calls: list[dict[str, Any]] = []

        if provider is not None:
            self.provider = provider
        elif self.routing.provider == "openai_compatible":
            settings = get_settings()
            self.provider = OpenAICompatibleProvider(
                base_url=self.routing.base_url or settings.llm_base_url,
                api_key=settings.llm_api_key,
            )
        else:
            self.provider = MockLLMProvider()

        if cache is not None:
            self.cache = cache
        else:
            cache_db = Path(get_settings().resolved_data_dir) / "llm_cache.sqlite"
            self.cache = LLMCache(cache_db)

        self.rate_limiter = rate_limiter or TokenBucketRateLimiter(self.routing.requests_per_minute)
        self.concurrency = concurrency

    def resolve_model(self, model_role: str) -> str:
        """将语义角色（cheap/strong/judge）映射为具体模型名。"""
        if self.routing.provider == "mock" and isinstance(self.provider, MockLLMProvider):
            role_map = {
                "cheap": self.routing.cheap,
                "strong": self.routing.strong,
                "judge": self.routing.judge,
            }
            return role_map.get(model_role, self.routing.cheap)
        if model_role == "strong":
            return self.routing.strong
        if model_role == "judge":
            return self.routing.judge
        return self.routing.cheap

    async def complete_structured(
        self,
        *,
        task: str,
        messages: list[LLMMessage],
        schema: type[TModel],
        model_role: str = "cheap",
        temperature: float = 0.0,
        prompt_version: str = "v0.3",
        job_id: str | None = None,
    ) -> StructuredResult[TModel]:
        """按四档优先级降级策略完成结构化输出，并写入缓存与审计表。"""
        if self.privacy_check:
            combined = "\n".join(m.content for m in messages if m.role != "system")
            assert_no_unredacted_pii(combined)

        model = self.resolve_model(model_role)
        cache_key = make_cache_key(model, f"{prompt_version}:{schema.__name__}", messages)
        cached = self.cache.get(cache_key)
        if cached is not None:
            cached_text, cached_usage = cached
            try:
                parsed = schema.model_validate_json(cached_text)
                self._record_call(
                    job_id=job_id,
                    stage=task,
                    model=model,
                    prompt_version=prompt_version,
                    usage=cached_usage,
                    cost=0.0,
                    latency_ms=0,
                    cache_hit=True,
                    ok=True,
                )
                return StructuredResult(
                    parsed=parsed,
                    raw=cached_text,
                    usage=cached_usage,
                    cost=0.0,
                    cache_hit=True,
                    degrade_tier=0,
                )
            except ValidationError:
                pass

        t0 = time.perf_counter()
        total_usage = TokenUsage()
        last_raw = ""
        last_err = ""
        json_schema = schema.model_json_schema()

        # 档位 1 -> 2 -> 3 逐级降级
        tiers: tuple[tuple[int, Literal["json_schema", "json_object", "text"]], ...] = (
            (1, "json_schema"),
            (2, "json_object"),
            (3, "text"),
        )
        for tier, mode in tiers:
            resp = await self._call_provider(
                model=model,
                messages=messages,
                temperature=temperature,
                response_mode=mode,
                json_schema=json_schema if mode == "json_schema" else None,
            )
            total_usage.tokens_in += resp.usage.tokens_in
            total_usage.tokens_out += resp.usage.tokens_out
            last_raw = resp.text

            parsed_obj, err_msg = self._try_parse(schema, resp.text, allow_extract=(tier == 3))
            if parsed_obj is not None:
                cost = calculate_cost(
                    model, total_usage.tokens_in, total_usage.tokens_out, self.pricing
                )
                canonical = parsed_obj.model_dump_json()
                self.cache.set(cache_key, canonical, total_usage)
                self._record_call(
                    job_id=job_id,
                    stage=task,
                    model=model,
                    prompt_version=prompt_version,
                    usage=total_usage,
                    cost=cost,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    cache_hit=False,
                    ok=True,
                )
                return StructuredResult(
                    parsed=parsed_obj,
                    raw=resp.text,
                    usage=total_usage,
                    cost=cost,
                    cache_hit=False,
                    degrade_tier=tier,
                )
            last_err = err_msg

        # 档位 4：一次修复重试（把校验报错原文回灌模型）
        repair_messages = [
            *messages,
            LLMMessage(role="assistant", content=last_raw),
            LLMMessage(
                role="user",
                content=(
                    f"上一次输出未通过 JSON Schema 校验：{last_err}。"
                    "请只输出修复后的合法 JSON 对象，不要附加解释。"
                ),
            ),
        ]
        repair_resp = await self._call_provider(
            model=model,
            messages=repair_messages,
            temperature=0.0,
            response_mode="json_object",
            json_schema=None,
        )
        total_usage.tokens_in += repair_resp.usage.tokens_in
        total_usage.tokens_out += repair_resp.usage.tokens_out
        last_raw = repair_resp.text

        parsed_obj, err_msg = self._try_parse(schema, repair_resp.text, allow_extract=True)
        cost = calculate_cost(model, total_usage.tokens_in, total_usage.tokens_out, self.pricing)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        if parsed_obj is not None:
            canonical = parsed_obj.model_dump_json()
            self.cache.set(cache_key, canonical, total_usage)
            self._record_call(
                job_id=job_id,
                stage=task,
                model=model,
                prompt_version=prompt_version,
                usage=total_usage,
                cost=cost,
                latency_ms=latency_ms,
                cache_hit=False,
                ok=True,
            )
            return StructuredResult(
                parsed=parsed_obj,
                raw=repair_resp.text,
                usage=total_usage,
                cost=cost,
                cache_hit=False,
                degrade_tier=4,
            )

        self._record_call(
            job_id=job_id,
            stage=task,
            model=model,
            prompt_version=prompt_version,
            usage=total_usage,
            cost=cost,
            latency_ms=latency_ms,
            cache_hit=False,
            ok=False,
            error=err_msg,
        )
        raise StructuredOutputError(
            message=f"结构化输出四档降级后仍校验失败：{err_msg}",
            raw_response=last_raw,
            details={
                "cost": cost,
                "tokens_in": total_usage.tokens_in,
                "tokens_out": total_usage.tokens_out,
            },
        )

    async def complete_text(
        self,
        *,
        task: str,
        messages: list[LLMMessage],
        model_role: str = "strong",
        temperature: float = 0.2,
        prompt_version: str = "v0.3",
        job_id: str | None = None,
    ) -> TextResult:
        """纯文本生成接口（含缓存、限流与成本审计）。"""
        if self.privacy_check:
            combined = "\n".join(m.content for m in messages if m.role != "system")
            assert_no_unredacted_pii(combined)

        model = self.resolve_model(model_role)
        cache_key = make_cache_key(model, f"{prompt_version}:text", messages)
        cached = self.cache.get(cache_key)
        if cached is not None:
            cached_text, cached_usage = cached
            self._record_call(
                job_id=job_id,
                stage=task,
                model=model,
                prompt_version=prompt_version,
                usage=cached_usage,
                cost=0.0,
                latency_ms=0,
                cache_hit=True,
                ok=True,
            )
            return TextResult(text=cached_text, usage=cached_usage, cost=0.0, cache_hit=True)

        t0 = time.perf_counter()
        resp = await self._call_provider(
            model=model,
            messages=messages,
            temperature=temperature,
            response_mode="text",
            json_schema=None,
        )
        cost = calculate_cost(model, resp.usage.tokens_in, resp.usage.tokens_out, self.pricing)
        self.cache.set(cache_key, resp.text, resp.usage)
        self._record_call(
            job_id=job_id,
            stage=task,
            model=model,
            prompt_version=prompt_version,
            usage=resp.usage,
            cost=cost,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            cache_hit=False,
            ok=True,
        )
        return TextResult(text=resp.text, usage=resp.usage, cost=cost, cache_hit=False)

    async def _call_provider(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float,
        response_mode: Literal["json_schema", "json_object", "text"],
        json_schema: dict[str, Any] | None,
    ) -> ProviderResponse:
        async def _invoke() -> ProviderResponse:
            await self.rate_limiter.acquire()
            return await self.provider.generate(
                model=model,
                messages=messages,
                temperature=temperature,
                response_mode=response_mode,
                json_schema=json_schema,
            )

        if self.concurrency is not None:
            await self.concurrency.acquire()
        try:
            res, _ = await run_with_retry(
                _invoke,
                delays=self.retry_delays,
                on_rate_limit=(self.concurrency.record_rate_limit if self.concurrency else None),
            )
            if self.concurrency is not None:
                await self.concurrency.record_success()
            return res
        finally:
            if self.concurrency is not None:
                await self.concurrency.release()

    @staticmethod
    def _try_parse(
        schema: type[TModel],
        raw_text: str,
        *,
        allow_extract: bool,
    ) -> tuple[TModel | None, str]:
        candidate = raw_text.strip()
        if allow_extract:
            extracted = extract_first_json_object(candidate)
            if extracted is not None:
                candidate = extracted
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError as exc:
            return None, f"JSON 解析错误：{exc}"
        try:
            return schema.model_validate(obj), ""
        except ValidationError as exc:
            return None, f"字段校验错误：{exc}"

    def drain_buffered_calls(self) -> list[dict[str, Any]]:
        """取出并清空内存中暂存的 LLMCall 审计记录，供流水线与业务行原子同事务批量写入。"""
        with self._audit_lock:
            if not self._pending_audit_calls:
                return []
            batch = self._pending_audit_calls
            self._pending_audit_calls = []
            return batch

    def _record_call(
        self,
        *,
        job_id: str | None,
        stage: str,
        model: str,
        prompt_version: str,
        usage: TokenUsage,
        cost: float,
        latency_ms: int,
        cache_hit: bool,
        ok: bool,
        error: str | None = None,
    ) -> None:
        if self.session_factory is None and not self.buffer_audit_calls:
            return
        record = {
            "id": f"call_{uuid.uuid4().hex[:14]}",
            "job_id": job_id,
            "stage": stage,
            "model": model,
            "prompt_version": prompt_version,
            "tokens_in": usage.tokens_in,
            "tokens_out": usage.tokens_out,
            "cost": cost,
            "latency_ms": latency_ms,
            "cache_hit": cache_hit,
            "ok": ok,
            "error": error[:500] if error else None,
        }
        if self.buffer_audit_calls:
            with self._audit_lock:
                self._pending_audit_calls.append(record)
            return
        assert self.session_factory is not None
        with self.session_factory() as db:
            db.add(LLMCall(**record))
            db.commit()


def _sanitize_probe_error(msg: str, secret: str) -> str:
    """脱敏探测错误信息中的密钥明文并限制长度。"""
    cleaned = msg.replace("\r", " ").replace("\n", " ").strip()
    if secret:
        cleaned = cleaned.replace(secret, "[密钥]")
    return cleaned[:240]


def _is_local_endpoint(base_url: str) -> bool:
    low = base_url.lower()
    return any(
        host in low
        for host in ("localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal")
    )


async def probe_llm_connection(payload: LLMConnectionTestRequest) -> LLMConnectionTestResponse:
    """并发探测 cheap/strong/judge 去重模型连通性（经唯一脱敏出口与 LLMGateway）。"""
    settings = get_settings()
    resolved_base_url = payload.base_url.strip() or settings.llm_base_url.strip()
    draft_key = (payload.api_key or "").strip()
    saved_key = settings.llm_api_key.strip()
    effective_key = draft_key or saved_key
    used_saved_key = (not bool(draft_key)) and bool(saved_key)

    slots: list[tuple[str, str, str]] = [
        ("cheap", "打标 (cheap)", payload.cheap.strip()),
        ("strong", "归纳 (strong)", payload.strong.strip()),
        ("judge", "裁判 (judge)", payload.judge.strip()),
    ]
    if any(not model_name for _, _, model_name in slots):
        return LLMConnectionTestResponse(
            ok=False,
            provider=payload.provider,
            resolved_base_url=resolved_base_url,
            used_saved_key=used_saved_key,
            message="请完整填写 cheap / strong / judge 模型名称",
        )

    if payload.provider == "openai_compatible":
        if not resolved_base_url:
            return LLMConnectionTestResponse(
                ok=False,
                provider="openai_compatible",
                resolved_base_url="",
                used_saved_key=used_saved_key,
                message="未填写接口 Base URL（且 .env 中 LLM_BASE_URL 为空）",
            )
        if not _is_local_endpoint(resolved_base_url) and not effective_key:
            return LLMConnectionTestResponse(
                ok=False,
                provider="openai_compatible",
                resolved_base_url=resolved_base_url,
                used_saved_key=False,
                message="未检测到 API Key，请先在密钥框输入或保存到 .env",
            )

    grouped: dict[str, tuple[str, list[str]]] = {}
    for role_key, role_label, model_name in slots:
        if model_name not in grouped:
            grouped[model_name] = (role_key, [role_label])
        else:
            grouped[model_name][1].append(role_label)

    probe_text = build_connectivity_probe_text()

    async def _probe_one(
        model_name: str,
        first_role: str,
        role_labels: list[str],
    ) -> LLMModelProbeResult:
        provider: LLMProvider
        if payload.provider == "openai_compatible":
            provider = OpenAICompatibleProvider(
                base_url=resolved_base_url,
                api_key=effective_key,
                timeout_sec=12.0,
            )
        else:
            provider = MockLLMProvider()

        gw = LLMGateway(
            provider=provider,
            routing=ModelRoutingConfig(
                provider=payload.provider,
                cheap=model_name,
                strong=model_name,
                judge=model_name,
                base_url=resolved_base_url,
            ),
            cache=LLMCache(None),
            session_factory=None,
            retry_delays=(),
        )
        t_one = time.perf_counter()
        try:
            res = await gw.complete_text(
                task="conn_probe",
                messages=[LLMMessage(role="user", content=probe_text)],
                model_role=first_role,
                temperature=0.0,
            )
            elapsed_ms = int((time.perf_counter() - t_one) * 1000)
            preview = res.text.replace("\r", " ").replace("\n", " ").strip()[:40]
            return LLMModelProbeResult(
                role_labels=role_labels,
                model=model_name,
                ok=True,
                latency_ms=elapsed_ms,
                reply_preview=preview or "OK",
            )
        except AppError as exc:
            elapsed_ms = int((time.perf_counter() - t_one) * 1000)
            body = str((exc.details or {}).get("body") or "").strip()
            raw_err = f"{exc.message}：{body[:120]}" if body else exc.message
            return LLMModelProbeResult(
                role_labels=role_labels,
                model=model_name,
                ok=False,
                latency_ms=elapsed_ms,
                error=_sanitize_probe_error(raw_err, effective_key),
            )
        except (ProviderRateLimitError, ProviderTransientError) as exc:
            elapsed_ms = int((time.perf_counter() - t_one) * 1000)
            return LLMModelProbeResult(
                role_labels=role_labels,
                model=model_name,
                ok=False,
                latency_ms=elapsed_ms,
                error=_sanitize_probe_error(str(exc), effective_key),
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - t_one) * 1000)
            return LLMModelProbeResult(
                role_labels=role_labels,
                model=model_name,
                ok=False,
                latency_ms=elapsed_ms,
                error=_sanitize_probe_error(f"调用异常：{exc}", effective_key),
            )

    t0 = time.perf_counter()
    results = list(
        await asyncio.gather(
            *(
                _probe_one(model_name, first_role, role_labels)
                for model_name, (first_role, role_labels) in grouped.items()
            )
        )
    )
    total_ms = int((time.perf_counter() - t0) * 1000)
    ok_count = sum(1 for r in results if r.ok)
    all_ok = ok_count == len(results)

    if all_ok:
        message = f"连接测试通过（共验证 {len(results)} 个模型）"
    elif ok_count > 0:
        message = (
            f"部分模型未通过（{ok_count}/{len(results)} 连通），"
            "请检查失败模型名是否与当前接口网关匹配"
        )
    else:
        first_err = next((r.error for r in results if r.error), "连接测试失败")
        message = first_err

    return LLMConnectionTestResponse(
        ok=all_ok,
        provider=payload.provider,
        resolved_base_url=resolved_base_url,
        used_saved_key=used_saved_key,
        latency_ms=total_ms,
        results=results,
        message=message,
    )
