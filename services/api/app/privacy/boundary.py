"""送给 LLM 前的唯一脱敏边界出口（prepare_for_llm 与运行时防泄漏断言）。"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from app.core.errors import AppError
from app.privacy.redactor import Redactor
from app.privacy.rules import default_redaction_rules
from app.schemas.privacy import RedactionRuleConfig


class MessageLike(Protocol):
    """兼容 ORM Message 与轻量消息对象的最小协议。"""

    role: str
    content: str
    turn: int
    redacted_at: datetime | None


@dataclass(slots=True)
class PreparedInput:
    """经过脱敏断言与截断后允许进入 LLMGateway 的文本载荷。"""

    conversation_id: str
    text: str
    truncated: bool
    original_turns: int
    kept_turns: int
    approx_tokens: int


def _estimate_tokens(text: str) -> int:
    """粗略估算中英混排 token 数（约 2 字符 ≈ 1 token）。"""
    return max(1, (len(text) + 1) // 2)


def _format_turn(msg: MessageLike) -> str:
    return f"[{msg.role}#{msg.turn}] {msg.content}"


def prepare_for_llm(
    messages: Sequence[MessageLike],
    *,
    conversation_id: str = "",
    max_tokens: int = 2000,
    head_turns: int = 2,
    tail_turns: int = 3,
) -> PreparedInput:
    """唯一 LLM 输入构造器：断言全部消息已脱敏，并按首 2 轮 + 末 3 轮与 token 上限截断。"""
    if not messages:
        raise AppError(
            code="E_PRIVACY_EMPTY_INPUT",
            message="会话消息为空，无法构造 LLM 输入",
            status_code=400,
        )

    ordered = sorted(messages, key=lambda m: m.turn)
    for msg in ordered:
        if msg.redacted_at is None:
            raise AppError(
                code="E_PRIVACY_UNREDACTED",
                message="检测到未脱敏消息（redacted_at 为空），禁止送入模型",
                status_code=500,
                details={"conversation_id": conversation_id, "turn": msg.turn},
            )

    original_turns = len(ordered)
    truncated = False

    if original_turns > head_turns + tail_turns:
        omitted = original_turns - head_turns - tail_turns
        head_lines = [_format_turn(m) for m in ordered[:head_turns]]
        tail_lines = [_format_turn(m) for m in ordered[-tail_turns:]]
        lines = [*head_lines, f"[...已省略 {omitted} 轮...]", *tail_lines]
        kept_turns = head_turns + tail_turns
        truncated = True
    else:
        lines = [_format_turn(m) for m in ordered]
        kept_turns = original_turns

    text = "\n".join(lines)
    max_chars = max(120, max_tokens * 2)
    if len(text) > max_chars:
        half = (max_chars - 32) // 2
        text = f"{text[:half]}\n[...内容已截断...]\n{text[-half:]}"
        truncated = True

    return PreparedInput(
        conversation_id=conversation_id,
        text=text,
        truncated=truncated,
        original_turns=original_turns,
        kept_turns=kept_turns,
        approx_tokens=_estimate_tokens(text),
    )


_DEFAULT_ACTIVE_REDACTOR: Redactor | None = None


def _get_default_active_redactor() -> Redactor:
    """懒加载并复用默认已启用脱敏规则的编译实例，避免每次外发调用重编正则。"""
    global _DEFAULT_ACTIVE_REDACTOR
    if _DEFAULT_ACTIVE_REDACTOR is None:
        active_rules = [r for r in default_redaction_rules() if r.enabled]
        _DEFAULT_ACTIVE_REDACTOR = Redactor(active_rules)
    return _DEFAULT_ACTIVE_REDACTOR


def assert_no_unredacted_pii(
    text: str,
    rules: Sequence[RedactionRuleConfig] | None = None,
) -> None:
    """运行时安全断言：检查待发送文本中是否残留已启用核心脱敏规则命中。"""
    redactor = _get_default_active_redactor() if rules is None else Redactor(list(rules))
    _, hits = redactor.redact_text(text)
    if hits:
        raise AppError(
            code="E_PRIVACY_LEAK_DETECTED",
            message="待发送载荷中仍包含未脱敏敏感信息，已拦截",
            status_code=500,
            details={"matched_rules": sorted(hits.keys())},
        )


@dataclass(slots=True)
class _ConnectivityProbeTurn:
    role: str
    content: str
    turn: int
    redacted_at: datetime | None


def build_connectivity_probe_text() -> str:
    """经唯一脱敏出口构造 LLM 连通性自检文本。"""
    prepared = prepare_for_llm(
        [
            _ConnectivityProbeTurn(
                role="user",
                content="连通性自检，请仅回复 OK",
                turn=1,
                redacted_at=datetime.now(UTC),
            )
        ],
        conversation_id="llm_conn_probe",
    )
    return prepared.text
