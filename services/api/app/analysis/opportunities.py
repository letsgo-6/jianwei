"""L2 需求机会卡片批量生成模块（只依赖 LLMClient 接口，严禁 import gateway）。"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from app.llm.interfaces import LLMClient, LLMMessage, StructuredOutputError
from app.llm.prompts.loader import load_prompt
from app.schemas.opportunities import BatchOpportunityCardOutput

OPPORTUNITY_BATCH_SIZE = 8


@dataclass(frozen=True, slots=True)
class OpportunityCandidateInput:
    """送入强模型生成机会卡片的候选簇摘要信息。"""

    cluster_id: str
    cluster_label: str
    parent_label: str | None
    size: int
    share: float
    failure_rate: float
    dsat_rate: float
    top_failure_types: list[str]
    samples: list[str]


@dataclass(frozen=True, slots=True)
class GeneratedOpportunityCard:
    """单个候选簇生成的需求标题、问题与建议列表。"""

    cluster_id: str
    title: str
    problem: str
    suggestions: list[str]


def _fallback_card(c: OpportunityCandidateInput) -> GeneratedOpportunityCard:
    first_sample = c.samples[0][:36] if c.samples else c.cluster_label
    return GeneratedOpportunityCard(
        cluster_id=c.cluster_id,
        title=f"改善「{c.cluster_label}」场景解决率",
        problem=(
            f"「{c.cluster_label}」覆盖 {c.size} 条会话（占 {c.share * 100:.1f}%），"
            f"失败率 {c.failure_rate * 100:.1f}%；代表原话：「{first_sample}」。"
        ),
        suggestions=[
            f"围绕「{c.cluster_label}」补齐前置校验与明确状态反馈",
            "针对高频失败节点增加人工工单或转接引导",
        ],
    )


async def generate_opportunity_cards(
    candidates: Sequence[OpportunityCandidateInput],
    *,
    llm: LLMClient,
    job_id: str | None = None,
    prompt_version: str = "v0.1",
) -> tuple[dict[str, GeneratedOpportunityCard], float]:
    """按批（最多 8 个候选簇/次）调用强模型生成卡片描述与改进建议，含降级兜底。"""
    if not candidates:
        return {}, 0.0

    prompt_tmpl = load_prompt("opportunity", prompt_version)
    cards_map: dict[str, GeneratedOpportunityCard] = {}
    total_cost = 0.0

    for start in range(0, len(candidates), OPPORTUNITY_BATCH_SIZE):
        batch = candidates[start : start + OPPORTUNITY_BATCH_SIZE]
        req_payload = {
            "candidates": [
                {
                    "cluster_id": c.cluster_id,
                    "cluster_label": c.cluster_label,
                    "parent_label": c.parent_label,
                    "size": c.size,
                    "share": c.share,
                    "failure_rate": c.failure_rate,
                    "dsat_rate": c.dsat_rate,
                    "top_failure_types": c.top_failure_types,
                    "samples": [s[:80] for s in c.samples[:3]],
                }
                for c in batch
            ]
        }
        messages = [
            LLMMessage(role="system", content=prompt_tmpl.body),
            LLMMessage(
                role="user",
                content=json.dumps(req_payload, ensure_ascii=False),
            ),
        ]

        parsed_by_id: dict[str, GeneratedOpportunityCard] = {}
        try:
            res = await llm.complete_structured(
                task="score",
                messages=messages,
                schema=BatchOpportunityCardOutput,
                model_role="strong",
                temperature=0.2,
                prompt_version=prompt_tmpl.full_version,
                job_id=job_id,
            )
            total_cost += res.cost
            for item in res.parsed.cards:
                parsed_by_id[item.cluster_id] = GeneratedOpportunityCard(
                    cluster_id=item.cluster_id,
                    title=item.title.strip(),
                    problem=item.problem.strip(),
                    suggestions=[s.strip() for s in item.suggestions if s.strip()][:3],
                )
        except StructuredOutputError as exc:
            total_cost += float(exc.details.get("cost") or 0.0)

        for cand in batch:
            generated = parsed_by_id.get(cand.cluster_id)
            if generated and generated.title and generated.suggestions:
                cards_map[cand.cluster_id] = generated
            else:
                cards_map[cand.cluster_id] = _fallback_card(cand)

    return cards_map, total_cost
