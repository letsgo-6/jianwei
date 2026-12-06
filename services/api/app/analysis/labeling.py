"""L2 单条会话打标逻辑（严禁直接 import gateway，仅依赖 LLMClient 协议与 prepare_for_llm）。"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.analysis.evidence import locate_evidence
from app.llm.interfaces import LLMClient, LLMMessage, TokenUsage
from app.llm.prompts.loader import PromptTemplate
from app.privacy.boundary import prepare_for_llm
from app.schemas.jobs import LabelOutput


class LabelMessageLike(Protocol):
    """打标输入消息协议。"""

    id: str
    role: str
    content: str
    turn: int
    redacted_at: datetime | None


@dataclass(slots=True)
class LabelExecutionResult:
    """单条会话打标执行结果（含校验与证据定位）。"""

    parsed: LabelOutput
    raw_response: str
    input_hash: str
    usage: TokenUsage
    cost: float
    cache_hit: bool
    evidence_message_id: str | None
    evidence_start: int | None
    evidence_end: int | None
    evidence_valid: bool


async def label_single_conversation(
    conversation_id: str,
    messages: Sequence[LabelMessageLike],
    *,
    llm: LLMClient,
    prompt_template: PromptTemplate,
    model_role: str = "cheap",
    job_id: str | None = None,
) -> LabelExecutionResult:
    """执行单条会话打标：prepare_for_llm -> LLMClient -> locate_evidence。"""
    prepared = prepare_for_llm(messages, conversation_id=conversation_id)
    input_hash = hashlib.sha256(
        f"{prompt_template.full_version}\n{prepared.text}".encode()
    ).hexdigest()

    llm_messages = [
        LLMMessage(role="system", content=prompt_template.body),
        LLMMessage(role="user", content=f"请对以下脱敏对话打标：\n{prepared.text}"),
    ]

    result = await llm.complete_structured(
        task="label",
        messages=llm_messages,
        schema=LabelOutput,
        model_role=model_role,
        temperature=0.0,
        prompt_version=prompt_template.full_version,
        job_id=job_id,
    )

    loc = locate_evidence(messages, result.parsed.evidence)
    return LabelExecutionResult(
        parsed=result.parsed,
        raw_response=result.raw,
        input_hash=input_hash,
        usage=result.usage,
        cost=result.cost,
        cache_hit=result.cache_hit,
        evidence_message_id=loc.message_id,
        evidence_start=loc.start,
        evidence_end=loc.end,
        evidence_valid=loc.valid,
    )
