"""LLM 网关抽象接口与错误定义（analysis 层仅依赖本文件，不依赖 gateway 实现）。"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

from pydantic import BaseModel

from app.core.errors import AppError

TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(slots=True)
class LLMMessage:
    """统一对话消息结构。"""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(slots=True)
class TokenUsage:
    """单次调用 Token 用量。"""

    tokens_in: int = 0
    tokens_out: int = 0


@dataclass(slots=True)
class ProviderResponse:
    """底层 Provider 原始返回。"""

    text: str
    usage: TokenUsage
    model: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StructuredResult[TModel: BaseModel]:
    """结构化输出调用结果。"""

    parsed: TModel
    raw: str
    usage: TokenUsage
    cost: float
    cache_hit: bool
    degrade_tier: int = 1


@dataclass(slots=True)
class TextResult:
    """纯文本输出调用结果。"""

    text: str
    usage: TokenUsage
    cost: float
    cache_hit: bool


class StructuredOutputError(AppError):
    """四档结构化降级及修复重试仍失败时抛出。"""

    def __init__(self, message: str, raw_response: str = "", details: dict[str, Any] | None = None):
        merged = {"raw_response": raw_response[:500], **(details or {})}
        super().__init__(
            code="E_LABEL_SCHEMA",
            message=message,
            status_code=502,
            details=merged,
        )
        self.raw_response = raw_response


class ProviderRateLimitError(Exception):
    """上游触发限流（HTTP 429）。"""


class ProviderTransientError(Exception):
    """上游可重试瞬态错误（5xx / 网络超时）。"""


class LLMProvider(Protocol):
    """底层模型供应商统一接口（mock / openai_compatible 实现此协议）。"""

    async def generate(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.0,
        response_mode: Literal["json_schema", "json_object", "text"] = "text",
        json_schema: dict[str, Any] | None = None,
    ) -> ProviderResponse: ...


class LLMClient(Protocol):
    """供 L2 分析模块注入的网关协议。"""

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
    ) -> StructuredResult[TModel]: ...

    async def complete_text(
        self,
        *,
        task: str,
        messages: list[LLMMessage],
        model_role: str = "strong",
        temperature: float = 0.2,
        prompt_version: str = "v0.3",
        job_id: str | None = None,
    ) -> TextResult: ...
