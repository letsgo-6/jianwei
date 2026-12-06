"""OpenAI 兼容协议适配器（支持 DeepSeek / Qwen / 本地 vLLM，唯一使用 httpx 的 Provider）。"""

from typing import Any, Literal

import httpx

from app.core.errors import AppError
from app.llm.interfaces import (
    LLMMessage,
    ProviderRateLimitError,
    ProviderResponse,
    ProviderTransientError,
    TokenUsage,
)


class OpenAICompatibleProvider:
    """对接标准 /v1/chat/completions 端点。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_sec: float = 45.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_sec = timeout_sec

    async def generate(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.0,
        response_mode: Literal["json_schema", "json_object", "text"] = "text",
        json_schema: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        if not self.base_url:
            raise AppError(
                code="E_LLM_CONFIG",
                message="未配置 LLM_BASE_URL，无法使用 openai_compatible 模式",
                status_code=400,
            )

        endpoint = (
            self.base_url
            if self.base_url.endswith("/chat/completions")
            else f"{self.base_url}/chat/completions"
        )
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
        }
        if response_mode == "json_schema" and json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_output",
                    "strict": True,
                    "schema": json_schema,
                },
            }
        elif response_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}

        try:
            async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                resp = await client.post(endpoint, headers=headers, json=payload)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderTransientError(f"LLM 网络异常：{exc}") from exc

        if resp.status_code == 429:
            raise ProviderRateLimitError("上游模型接口返回 429 限流")
        if resp.status_code >= 500:
            raise ProviderTransientError(f"上游模型服务 5xx 错误：HTTP {resp.status_code}")
        if resp.status_code >= 400:
            raise AppError(
                code="E_LLM_UPSTREAM",
                message=f"上游模型调用被拒绝：HTTP {resp.status_code}",
                status_code=502,
                details={"body": resp.text[:400]},
            )

        data = resp.json()
        choices = data.get("choices") or []
        text = ""
        if choices:
            text = str((choices[0].get("message") or {}).get("content") or "")

        raw_usage = data.get("usage") or {}
        usage = TokenUsage(
            tokens_in=int(raw_usage.get("prompt_tokens") or 0),
            tokens_out=int(raw_usage.get("completion_tokens") or 0),
        )
        return ProviderResponse(text=text, usage=usage, model=model, raw=data)
