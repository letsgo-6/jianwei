"""簇批量命名（8 簇 × 5 代表摘要）与二级大类语义聚合（B4）。"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sklearn.cluster import KMeans

from app.analysis.embedding import DeterministicNgramBackend
from app.llm.interfaces import LLMClient, LLMMessage, StructuredOutputError
from app.llm.prompts.loader import load_prompt
from app.schemas.clusters import BatchClusterNameOutput, Level2GroupingOutput
from app.schemas.privacy import ClusteringConfig

NAME_BATCH_SIZE = 8
MAX_SAMPLES_PER_CLUSTER = 5
LEVEL2_DIRECT_THRESHOLD = 20


@dataclass(frozen=True, slots=True)
class ClusterNamingInput:
    """待命名的一级簇输入信息。"""

    cluster_id: str
    size: int
    is_outlier: bool
    sample_summaries: list[str]


@dataclass(frozen=True, slots=True)
class NamedL1Cluster:
    """一级簇命名结果。"""

    cluster_id: str
    name: str
    description: str
    size: int
    share: float
    is_outlier: bool
    named_by_llm: bool


@dataclass(frozen=True, slots=True)
class L2CategoryDraft:
    """二级意图大类草案（含可解释性归类依据 rationale）。"""

    name: str
    rationale: str
    child_cluster_ids: list[str]


@dataclass(frozen=True, slots=True)
class NamingStageOutput:
    """B4 第 5 阶段命名与二级聚合完整产出。"""

    l1_clusters: dict[str, NamedL1Cluster]
    l2_categories: list[L2CategoryDraft]
    total_cost: float
    name_llm_calls: int
    group_llm_calls: int


def _fallback_cluster_name(c: ClusterNamingInput, idx: int) -> tuple[str, str]:
    if c.is_outlier:
        return "未归类长尾", "密度聚类噪声与极低频长尾样本集合"
    head = c.sample_summaries[0] if c.sample_summaries else ""
    cleaned = re.sub(r"\[[^\]]+\]", "", head).strip()
    snippet = re.sub(r"[，。！？?,.!:\s]+", "", cleaned)[:10] or f"常见场景{idx + 1}"
    return f"{snippet}", f"围绕「{cleaned[:30] or snippet}」的用户对话诉求"


async def name_l1_clusters_in_batches(
    clusters: Sequence[ClusterNamingInput],
    *,
    total_conversations: int,
    llm: LLMClient,
    config: ClusteringConfig,
    job_id: str | None = None,
    prompt_version: str = "v0.1",
) -> tuple[dict[str, NamedL1Cluster], float, int]:
    """按簇大小降序，每批 8 簇 × 5 代表摘要调用一次强模型（最多覆盖 Top max_named_clusters）。"""
    prompt_tmpl = load_prompt("name", prompt_version)
    denom = max(1, total_conversations)

    regular = sorted(
        [c for c in clusters if not c.is_outlier],
        key=lambda item: (-item.size, item.cluster_id),
    )
    outliers = [c for c in clusters if c.is_outlier]

    top_clusters = regular[: config.max_named_clusters]
    tail_clusters = regular[config.max_named_clusters :]

    named_map: dict[str, NamedL1Cluster] = {}
    total_cost = 0.0
    llm_calls = 0

    for batch_start in range(0, len(top_clusters), NAME_BATCH_SIZE):
        batch = top_clusters[batch_start : batch_start + NAME_BATCH_SIZE]
        req_payload = {
            "clusters": [
                {
                    "cluster_id": c.cluster_id,
                    "size": c.size,
                    "samples": [s[:80] for s in c.sample_summaries[:MAX_SAMPLES_PER_CLUSTER]],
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

        llm_calls += 1
        by_id: dict[str, tuple[str, str]] = {}
        try:
            res = await llm.complete_structured(
                task="name",
                messages=messages,
                schema=BatchClusterNameOutput,
                model_role="strong",
                temperature=0.2,
                prompt_version=prompt_tmpl.full_version,
                job_id=job_id,
            )
            total_cost += res.cost
            for item in res.parsed.items:
                by_id[item.cluster_id] = (item.name.strip(), item.description.strip())
        except StructuredOutputError as exc:
            total_cost += float(exc.details.get("cost") or 0.0)

        for local_idx, c in enumerate(batch):
            if c.cluster_id in by_id and by_id[c.cluster_id][0]:
                c_name, c_desc = by_id[c.cluster_id]
                used_llm = True
            else:
                c_name, c_desc = _fallback_cluster_name(c, batch_start + local_idx)
                used_llm = False
            named_map[c.cluster_id] = NamedL1Cluster(
                cluster_id=c.cluster_id,
                name=c_name,
                description=c_desc,
                size=c.size,
                share=round(c.size / denom, 6),
                is_outlier=False,
                named_by_llm=used_llm,
            )

    for tail_idx, c in enumerate(tail_clusters):
        c_name, c_desc = _fallback_cluster_name(c, config.max_named_clusters + tail_idx)
        named_map[c.cluster_id] = NamedL1Cluster(
            cluster_id=c.cluster_id,
            name=f"{c_name}（长尾）",
            description=c_desc,
            size=c.size,
            share=round(c.size / denom, 6),
            is_outlier=False,
            named_by_llm=False,
        )

    for c in outliers:
        named_map[c.cluster_id] = NamedL1Cluster(
            cluster_id=c.cluster_id,
            name="未归类长尾",
            description="密度聚类噪声或极分散长尾会话，视图层默认折叠入「其他」",
            size=c.size,
            share=round(c.size / denom, 6),
            is_outlier=True,
            named_by_llm=False,
        )

    return named_map, total_cost, llm_calls


async def aggregate_l2_categories(
    named_l1: dict[str, NamedL1Cluster],
    *,
    llm: LLMClient,
    config: ClusteringConfig,
    job_id: str | None = None,
    prompt_version: str = "v0.1",
) -> tuple[list[L2CategoryDraft], float, int]:
    """仅用 L1 簇名 + 描述 + 占比执行二级聚合（严禁喂入会话向量），生成 8–15 类。"""
    prompt_tmpl = load_prompt("group", prompt_version)
    candidates = sorted(
        [c for c in named_l1.values() if not c.is_outlier],
        key=lambda item: (-item.size, item.cluster_id),
    )
    if not candidates:
        return [], 0.0, 0

    candidate_group_ids: dict[str, int] = {}
    if len(candidates) > LEVEL2_DIRECT_THRESHOLD:
        # > 20 个簇时先按 L1 簇名做 KMeans 候选预分组，再交 LLM 修正命名（不传向量）
        name_texts = [f"{c.name} {c.description}" for c in candidates]
        vecs = DeterministicNgramBackend().encode(name_texts)
        k = min(12, max(8, len(candidates) // 3), len(candidates))
        km = KMeans(n_clusters=k, random_state=config.random_state, n_init="auto")
        preds = km.fit_predict(vecs)
        for c, gid in zip(candidates, preds, strict=True):
            candidate_group_ids[c.cluster_id] = int(gid)

    req_clusters: list[dict[str, Any]] = []
    for c in candidates:
        entry: dict[str, Any] = {
            "cluster_id": c.cluster_id,
            "name": c.name,
            "description": c.description,
            "share": c.share,
        }
        if c.cluster_id in candidate_group_ids:
            entry["candidate_group"] = candidate_group_ids[c.cluster_id]
        req_clusters.append(entry)

    messages = [
        LLMMessage(role="system", content=prompt_tmpl.body),
        LLMMessage(
            role="user",
            content=json.dumps({"clusters": req_clusters}, ensure_ascii=False),
        ),
    ]

    cost = 0.0
    drafts: list[L2CategoryDraft] = []
    assigned: set[str] = set()
    valid_ids = {c.cluster_id for c in candidates}

    try:
        res = await llm.complete_structured(
            task="group",
            messages=messages,
            schema=Level2GroupingOutput,
            model_role="strong",
            temperature=0.2,
            prompt_version=prompt_tmpl.full_version,
            job_id=job_id,
        )
        cost = res.cost
        for g in res.parsed.groups:
            clean_children: list[str] = []
            for cid in g.child_cluster_ids:
                if cid in valid_ids and cid not in assigned:
                    clean_children.append(cid)
                    assigned.add(cid)
            if clean_children:
                drafts.append(
                    L2CategoryDraft(
                        name=g.name.strip() or "通用咨询",
                        rationale=g.rationale.strip() or "按一级意图语义与业务归口聚合",
                        child_cluster_ids=clean_children,
                    )
                )
    except StructuredOutputError as exc:
        cost = float(exc.details.get("cost") or 0.0)

    # 兜底确保所有非噪声 L1 簇均归入某一 L2 大类
    unassigned = [c.cluster_id for c in candidates if c.cluster_id not in assigned]
    if unassigned:
        drafts.append(
            L2CategoryDraft(
                name="综合服务咨询",
                rationale="汇总未被显式分组归类的常规及长尾一级意图簇",
                child_cluster_ids=unassigned,
            )
        )

    return drafts, cost, 1
