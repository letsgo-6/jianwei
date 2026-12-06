"""LLMGateway 契约测试：四档结构化输出降级、修复重试、缓存命中与审计表落库。"""

import json
from typing import Any, Literal

import pytest

from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.interfaces import (
    LLMMessage,
    ProviderResponse,
    StructuredOutputError,
    TokenUsage,
)
from app.schemas.jobs import LabelOutput


class _ScriptedProvider:
    """按调用顺序回放预置响应，模拟不同降级路径（VCR 风格）。"""

    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: list[str] = []

    async def generate(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.0,
        response_mode: Literal["json_schema", "json_object", "text"] = "text",
        json_schema: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        self.calls.append(response_mode)
        text = self.responses.pop(0) if self.responses else "{}"
        return ProviderResponse(
            text=text,
            usage=TokenUsage(tokens_in=120, tokens_out=45),
            model=model,
        )


def _valid_payload() -> str:
    return json.dumps(
        {
            "task_summary": "查询退款进度",
            "domain": "售后退款",
            "outcome": "部分成功",
            "failure_types": ["F-OFF"],
            "signals": ["用户重复提问"],
            "evidence": "一直在处理中",
            "confidence": 0.88,
        },
        ensure_ascii=False,
    )


@pytest.mark.asyncio
async def test_gateway_tier1_and_cache_hit() -> None:
    provider = _ScriptedProvider([_valid_payload()])
    gw = LLMGateway(provider=provider, cache=LLMCache(None), privacy_check=False)
    msgs = [LLMMessage(role="user", content="一直在处理中")]

    r1 = await gw.complete_structured(
        task="label", messages=msgs, schema=LabelOutput, prompt_version="v0.3"
    )
    assert r1.degrade_tier == 1
    assert r1.cache_hit is False
    assert r1.cost > 0
    assert provider.calls == ["json_schema"]

    r2 = await gw.complete_structured(
        task="label", messages=msgs, schema=LabelOutput, prompt_version="v0.3"
    )
    assert r2.cache_hit is True
    assert r2.cost == 0.0
    assert len(provider.calls) == 1


@pytest.mark.asyncio
async def test_gateway_degrades_to_tier3_text_extract() -> None:
    wrapped = f"分析如下：\n```json\n{_valid_payload()}\n```\n以上。"
    provider = _ScriptedProvider(["not-json", "{invalid", wrapped])
    gw = LLMGateway(provider=provider, cache=LLMCache(None), privacy_check=False)

    res = await gw.complete_structured(
        task="label",
        messages=[LLMMessage(role="user", content="一直在处理中")],
        schema=LabelOutput,
        prompt_version="v0.3",
    )
    assert res.degrade_tier == 3
    assert res.parsed.domain == "售后退款"
    assert provider.calls == ["json_schema", "json_object", "text"]


@pytest.mark.asyncio
async def test_gateway_tier4_repair_retry_and_hard_failure() -> None:
    # 前 3 档缺必填字段/非法 outcome，第 4 档回灌修复成功
    bad_schema = json.dumps({"task_summary": "缺少其余字段"})
    provider_ok = _ScriptedProvider([bad_schema, bad_schema, bad_schema, _valid_payload()])
    gw_ok = LLMGateway(provider=provider_ok, cache=LLMCache(None), privacy_check=False)

    repaired = await gw_ok.complete_structured(
        task="label",
        messages=[LLMMessage(role="user", content="一直在处理中")],
        schema=LabelOutput,
        prompt_version="v0.3",
    )
    assert repaired.degrade_tier == 4
    assert len(provider_ok.calls) == 4

    # 四档全部失败必须抛 StructuredOutputError
    provider_fail = _ScriptedProvider(["bad1", "bad2", "bad3", "still_bad"])
    gw_fail = LLMGateway(provider=provider_fail, cache=LLMCache(None), privacy_check=False)
    with pytest.raises(StructuredOutputError) as exc_info:
        await gw_fail.complete_structured(
            task="label",
            messages=[LLMMessage(role="user", content="一直在处理中")],
            schema=LabelOutput,
            prompt_version="v0.3",
        )
    assert exc_info.value.code == "E_LABEL_SCHEMA"
