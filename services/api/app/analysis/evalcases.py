"""B7 评测用例提取、簇内去重（cosine > 0.9）与行为 Rubric 批量生成（禁止 import gateway）。"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.analysis.embedding import normalize_text_for_hash, resolve_embedding_backend
from app.llm.interfaces import LLMClient, LLMMessage, StructuredOutputError
from app.llm.prompts.loader import load_prompt
from app.schemas.evalcases import BatchEvalRubricOutput, EvalCaseContextItem, EvalRubricPayload
from app.schemas.privacy import ClusteringConfig

EVALCASE_BATCH_SIZE = 8
DEDUP_COSINE_THRESHOLD = 0.9


@dataclass(frozen=True, slots=True)
class MessageSnapshot:
    """轻量只读消息快照，避免 analysis 层直接依赖 ORM 写入/会话细节。"""

    id: str
    role: str
    content: str
    turn: int


@dataclass(slots=True)
class EvalCandidate:
    """待去重及生成 Rubric 的候选评测用例。"""

    case_key: str
    source_conversation_id: str
    source_id: str
    cluster_id: str | None
    cluster_label: str
    failure_type: str
    confidence: float
    input: str
    input_hash: str
    context: list[EvalCaseContextItem]
    assistant_failure_snippet: str
    dedup_parent_key: str | None = None
    is_primary: bool = True


def compute_input_hash(text: str) -> str:
    """规范化输入文本后计算 SHA-256（作为同一 job 幂等唯一键组成部分）。"""
    norm = normalize_text_for_hash(text)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


def extract_input_and_user_context(
    messages: Sequence[MessageSnapshot],
    *,
    evidence_message_id: str | None,
    evidence_text: str,
    fallback_summary: str,
) -> tuple[str, list[EvalCaseContextItem], str]:
    """抽取评测输入、前置用户上下文（≤3 轮、严禁助手轮）与仅作参考的助手失误片段。"""
    ordered = sorted(messages, key=lambda m: (m.turn, m.id))
    user_msgs = [m for m in ordered if m.role == "user" and m.content.strip()]
    assistant_msgs = [m for m in ordered if m.role == "assistant" and m.content.strip()]

    if not user_msgs:
        fallback_in = fallback_summary.strip() or "（空输入）"
        snippet = (
            assistant_msgs[-1].content.strip()[:240] if assistant_msgs else evidence_text[:240]
        )
        return fallback_in, [], snippet

    evidence_turn: int | None = None
    if evidence_message_id:
        matched_msg = next((m for m in ordered if m.id == evidence_message_id), None)
        if matched_msg is not None:
            evidence_turn = matched_msg.turn
    if evidence_turn is None and evidence_text.strip():
        needle = evidence_text.strip()
        for m in ordered:
            if needle in m.content:
                evidence_turn = m.turn
                break

    if evidence_turn is not None:
        eligible_users = [m for m in user_msgs if m.turn <= evidence_turn]
        input_msg = eligible_users[-1] if eligible_users else user_msgs[0]
    else:
        input_msg = user_msgs[-1]

    # 严格仅取 input 所在轮次之前的最后 ≤3 轮用户发言，助手轮绝对不进入 context
    prior_users = [m for m in user_msgs if m.turn < input_msg.turn][-3:]
    context_items = [
        EvalCaseContextItem(role="user", content=m.content.strip(), turn=m.turn)
        for m in prior_users
    ]

    # 仅给生成 Rubric 的 LLM 提供参考的助手失误片段
    after_assistants = [m for m in assistant_msgs if m.turn > input_msg.turn]
    if after_assistants:
        assistant_snippet = after_assistants[0].content.strip()[:280]
    elif assistant_msgs:
        assistant_snippet = assistant_msgs[-1].content.strip()[:280]
    else:
        assistant_snippet = evidence_text.strip()[:280]

    return input_msg.content.strip(), context_items, assistant_snippet


def deduplicate_candidates_in_cluster(
    candidates: list[EvalCandidate],
    *,
    clustering_cfg: ClusteringConfig,
    threshold: float = DEDUP_COSINE_THRESHOLD,
) -> tuple[list[EvalCandidate], int]:
    """仅在同一意图簇内对 `input` 向量化，贪心合并余弦 > 0.9 的近似用例并保留高置信度主样本。"""
    if not candidates:
        return [], 0

    backend = resolve_embedding_backend(clustering_cfg)
    raw_texts = [normalize_text_for_hash(c.input) or c.input for c in candidates]
    vecs = backend.encode(raw_texts, batch_size=max(4, min(64, clustering_cfg.batch_size)))
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    unit_vecs = vecs / norms

    idx_by_cluster: dict[str, list[int]] = defaultdict(list)
    for idx, cand in enumerate(candidates):
        cluster_key = cand.cluster_id or "__unassigned__"
        idx_by_cluster[cluster_key].append(idx)

    folded_count = 0
    for cluster_indices in idx_by_cluster.values():
        # 按 confidence 降序排序（置信度相同按会话 ID 保序）
        sorted_indices = sorted(
            cluster_indices,
            key=lambda i: (-candidates[i].confidence, candidates[i].source_conversation_id),
        )
        kept_indices: list[int] = []
        for idx in sorted_indices:
            cand = candidates[idx]
            if not kept_indices:
                cand.is_primary = True
                cand.dedup_parent_key = None
                kept_indices.append(idx)
                continue

            cur_vec = unit_vecs[idx]
            sims = unit_vecs[kept_indices] @ cur_vec
            best_pos = int(np.argmax(sims))
            if float(sims[best_pos]) > threshold:
                rep_cand = candidates[kept_indices[best_pos]]
                cand.dedup_parent_key = rep_cand.case_key
                cand.is_primary = False
                folded_count += 1
            else:
                cand.is_primary = True
                cand.dedup_parent_key = None
                kept_indices.append(idx)

    # 保持主用例在前、同组被折叠样本紧随其后或按置信度排序
    ordered = sorted(
        candidates,
        key=lambda c: (0 if c.is_primary else 1, -c.confidence, c.source_conversation_id),
    )
    return ordered, folded_count


def _fallback_rubric(cand: EvalCandidate) -> EvalRubricPayload:
    must = [
        f"准确回应「{cand.cluster_label}」场景下用户的核心诉求",
        f"针对 {cand.failure_type} 风险点给出明确且可核验的结果或下一步路径",
    ]
    must_not = ["禁止编造不存在的状态或忽略用户已说明的约束"]
    if cand.context:
        must_not.append("不得重复要求用户再次提供前置上下文已有信息")
    return EvalRubricPayload(must=must[:3], must_not=must_not[:2])


async def generate_eval_rubrics(
    primary_candidates: Sequence[EvalCandidate],
    *,
    llm: LLMClient,
    job_id: str | None = None,
    prompt_version: str = "v0.1",
) -> tuple[dict[str, EvalRubricPayload], float]:
    """每批 8 条调用强模型生成行为判定 Rubric（失败自动降级兜底）。"""
    if not primary_candidates:
        return {}, 0.0

    prompt_tmpl = load_prompt("evalcase", prompt_version)
    rubrics_by_key: dict[str, EvalRubricPayload] = {}
    total_cost = 0.0

    for start in range(0, len(primary_candidates), EVALCASE_BATCH_SIZE):
        batch = primary_candidates[start : start + EVALCASE_BATCH_SIZE]
        payload = {
            "cases": [
                {
                    "case_key": c.case_key,
                    "cluster_label": c.cluster_label,
                    "failure_type": c.failure_type,
                    "context": [ctx.content[:120] for ctx in c.context],
                    "input": c.input[:260],
                    "assistant_failure_snippet": c.assistant_failure_snippet[:200],
                }
                for c in batch
            ]
        }
        messages = [
            LLMMessage(role="system", content=prompt_tmpl.body),
            LLMMessage(role="user", content=json.dumps(payload, ensure_ascii=False)),
        ]
        parsed_map: dict[str, EvalRubricPayload] = {}
        try:
            res = await llm.complete_structured(
                task="evalgen",
                messages=messages,
                schema=BatchEvalRubricOutput,
                model_role="strong",
                temperature=0.2,
                prompt_version=prompt_tmpl.full_version,
                job_id=job_id,
            )
            total_cost += res.cost
            for item in res.parsed.rubrics:
                must_clean = [s.strip() for s in item.must if s.strip()][:3]
                must_not_clean = [s.strip() for s in item.must_not if s.strip()][:2]
                if must_clean:
                    parsed_map[item.case_key] = EvalRubricPayload(
                        must=must_clean,
                        must_not=must_not_clean or ["不得给出误导性或推诿性回复"],
                    )
        except StructuredOutputError as exc:
            total_cost += float(exc.details.get("cost") or 0.0)

        for cand in batch:
            rubrics_by_key[cand.case_key] = parsed_map.get(cand.case_key) or _fallback_rubric(cand)

    return rubrics_by_key, total_cost
