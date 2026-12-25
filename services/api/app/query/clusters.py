"""L3 只读簇树查询层（所有簇读接口统一走 effective_tree，禁止绕过 overrides 直读机器表）。"""

from dataclasses import dataclass
from typing import Any

from sklearn.metrics import adjusted_rand_score
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.metrics import ClusterMetrics, compute_cluster_metrics
from app.models.analysis import Cluster, ClusterMember, ClusterOverride, ClusterStat
from app.models.dataset import Conversation
from app.models.job import Job, Label
from app.schemas.clusters import (
    ClusterConversationItem,
    ClusterConversationListResponse,
    ClusterDetailResponse,
    ClusterNodeRead,
    ClusterOverrideRead,
    ClusterSampleConversation,
    ClusterStabilityResponse,
    EffectiveClusterTreeResponse,
    OtherBucketRead,
)


@dataclass(slots=True)
class _LabelLite:
    """轻量列投影标签对象，避免 effective_tree 实例化万级完整 ORM。"""

    conversation_id: str
    outcome: str
    failure_types: list[str]
    signals: list[str]
    task_summary: str
    domain: str
    evidence: str
    confidence: float


@dataclass
class EffectiveComputation:
    """effective_tree 内部完整计算结果（供查询接口与 overrides 同步 cluster_stats 复用）。"""

    response: EffectiveClusterTreeResponse
    members_by_cluster: dict[str, list[str]]
    metrics_by_cluster: dict[str, ClusterMetrics]
    samples_by_cluster: dict[str, list[str]]
    outlier_cluster_ids: set[str]
    all_nodes_by_id: dict[str, ClusterNodeRead]
    labels_by_conv: dict[str, _LabelLite]
    probs_by_conv: dict[str, float]
    valid_l1_ids: set[str]
    valid_l2_ids: set[str]
    excluded_ids: set[str]


def _require_job(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )
    return job


def compute_effective_state(
    db: Session,
    job_id: str,
    *,
    include_excluded: bool = False,
) -> EffectiveComputation:
    """读取机器聚类与 labels，并按 created_at 顺序叠加 cluster_overrides 得到有效簇树。"""
    job = _require_job(db, job_id)
    cfg = job.config or {}
    c_cfg = cfg.get("clustering") if isinstance(cfg.get("clustering"), dict) else {}
    tail_threshold = float((c_cfg or {}).get("tail_share_threshold", 0.005))
    configured_outliers = set(cfg.get("outlier_cluster_ids") or [])

    clusters = list(
        db.scalars(
            select(Cluster)
            .where(Cluster.job_id == job_id)
            .order_by(Cluster.created_at.asc(), Cluster.id.asc())
        ).all()
    )
    member_rows = db.execute(
        select(
            ClusterMember.cluster_id,
            ClusterMember.conversation_id,
            ClusterMember.membership_prob,
            ClusterMember.is_outlier,
        ).where(ClusterMember.job_id == job_id)
    ).all()
    label_rows = db.execute(
        select(
            Label.conversation_id,
            Label.outcome,
            Label.failure_types,
            Label.signals,
            Label.task_summary,
            Label.domain,
            Label.evidence,
            Label.confidence,
        ).where(Label.job_id == job_id)
    ).all()
    overrides = list(
        db.scalars(
            select(ClusterOverride)
            .where(ClusterOverride.job_id == job_id)
            .order_by(ClusterOverride.created_at.asc(), ClusterOverride.id.asc())
        ).all()
    )
    stats_rows = list(
        db.scalars(select(ClusterStat).where(ClusterStat.job_id == job_id)).all()
    )

    labels_by_conv: dict[str, _LabelLite] = {
        cid: _LabelLite(
            conversation_id=cid,
            outcome=outcome,
            failure_types=list(failure_types or []),
            signals=list(signals or []),
            task_summary=task_summary,
            domain=domain,
            evidence=evidence,
            confidence=confidence,
        )
        for cid, outcome, failure_types, signals, task_summary, domain, evidence, confidence
        in label_rows
    }
    stats_by_cid = {st.cluster_id: st for st in stats_rows}

    l2_map: dict[str, dict[str, Any]] = {}
    l1_map: dict[str, dict[str, Any]] = {}
    for c in clusters:
        st = stats_by_cid.get(c.id)
        if c.level == 2:
            l2_map[c.id] = {
                "id": c.id,
                "label": c.label,
                "description": c.description,
                "value_weight": float(st.value_weight) if st else 3.0,
                "samples": list(st.sample_conversation_ids) if st else [],
                "excluded": False,
            }
        else:
            l1_map[c.id] = {
                "id": c.id,
                "parent_id": c.parent_id,
                "label": c.label,
                "description": c.description,
                "members": [],
                "member_set": set(),
                "samples": list(st.sample_conversation_ids) if st else [],
                "value_weight": float(st.value_weight) if st else 3.0,
                "is_outlier": c.id in configured_outliers,
                "excluded": False,
            }

    probs_by_conv: dict[str, float] = {}
    outlier_flags: dict[str, list[bool]] = {}
    for m_cluster_id, m_conv_id, m_prob, m_is_outlier in member_rows:
        probs_by_conv[m_conv_id] = m_prob
        if m_cluster_id in l1_map:
            node = l1_map[m_cluster_id]
            if m_conv_id not in node["member_set"]:
                node["member_set"].add(m_conv_id)
                node["members"].append(m_conv_id)
            outlier_flags.setdefault(m_cluster_id, []).append(bool(m_is_outlier))

    for cid, flags in outlier_flags.items():
        if flags and all(flags):
            l1_map[cid]["is_outlier"] = True

    # 按时间顺序叠加人类修正（overlay）
    for ov in overrides:
        kind = ov.kind
        payload = ov.payload or {}
        if kind == "rename":
            target_id = ov.source_cluster_id or ov.target_cluster_id
            new_name = str(payload.get("name") or "").strip()
            new_desc = payload.get("description")
            if target_id in l1_map:
                if new_name:
                    l1_map[target_id]["label"] = new_name
                if isinstance(new_desc, str):
                    l1_map[target_id]["description"] = new_desc
            elif target_id in l2_map:
                if new_name:
                    l2_map[target_id]["label"] = new_name
                if isinstance(new_desc, str):
                    l2_map[target_id]["description"] = new_desc

        elif kind == "merge":
            src = ov.source_cluster_id
            dst = ov.target_cluster_id
            if src and dst and src != dst:
                if src in l1_map and dst in l1_map:
                    src_node = l1_map.pop(src)
                    dst_node = l1_map[dst]
                    for conv_id in src_node["members"]:
                        if conv_id not in dst_node["member_set"]:
                            dst_node["member_set"].add(conv_id)
                            dst_node["members"].append(conv_id)
                    if payload.get("name"):
                        dst_node["label"] = str(payload["name"]).strip()
                    dst_node["excluded"] = bool(dst_node["excluded"] and src_node["excluded"])
                elif src in l2_map and dst in l2_map:
                    l2_map.pop(src)
                    for l1 in l1_map.values():
                        if l1["parent_id"] == src:
                            l1["parent_id"] = dst
                    if payload.get("name"):
                        l2_map[dst]["label"] = str(payload["name"]).strip()

        elif kind == "move":
            if ov.conversation_id and ov.target_cluster_id in l1_map:
                conv_id = ov.conversation_id
                for l1 in l1_map.values():
                    if conv_id in l1["member_set"]:
                        l1["member_set"].remove(conv_id)
                        l1["members"] = [x for x in l1["members"] if x != conv_id]
                target_l1 = l1_map[ov.target_cluster_id]
                target_l1["member_set"].add(conv_id)
                target_l1["members"].append(conv_id)
                probs_by_conv[conv_id] = 1.0
            elif ov.source_cluster_id in l1_map and ov.target_cluster_id in l2_map:
                l1_map[ov.source_cluster_id]["parent_id"] = ov.target_cluster_id

        elif kind == "exclude":
            target_id = ov.source_cluster_id
            if target_id in l1_map:
                l1_map[target_id]["excluded"] = True
            elif target_id in l2_map:
                l2_map[target_id]["excluded"] = True
                for l1 in l1_map.values():
                    if l1["parent_id"] == target_id:
                        l1["excluded"] = True

    excluded_ids: set[str] = {
        cid for cid, node in l1_map.items() if node["excluded"]
    } | {cid for cid, node in l2_map.items() if node["excluded"]}

    # 计算总有效分母（不包含被排除簇中的会话）
    active_conv_ids: set[str] = set()
    for node in l1_map.values():
        if not node["excluded"]:
            active_conv_ids.update(node["members"])
    total_effective = sum(
        1
        for cid in active_conv_ids
        if cid in labels_by_conv and labels_by_conv[cid].outcome != "无法判断"
    )

    members_by_cluster: dict[str, list[str]] = {}
    metrics_by_cluster: dict[str, ClusterMetrics] = {}
    samples_by_cluster: dict[str, list[str]] = {}
    all_nodes_by_id: dict[str, ClusterNodeRead] = {}
    outlier_cluster_ids: set[str] = set()

    l1_reads: dict[str, ClusterNodeRead] = {}
    other_children: list[ClusterNodeRead] = []
    other_member_ids: list[str] = []

    active_l1_count = sum(1 for n in l1_map.values() if not n["excluded"])
    for cid, node in l1_map.items():
        if node["excluded"] and not include_excluded:
            continue

        conv_ids = list(node["members"])
        members_by_cluster[cid] = conv_ids
        node_labels = [labels_by_conv[c] for c in conv_ids if c in labels_by_conv]
        parent_vw = (
            float(l2_map[node["parent_id"]]["value_weight"])
            if node["parent_id"] in l2_map
            else float(node["value_weight"])
        )
        m = compute_cluster_metrics(
            node_labels,
            total_effective_conversations=total_effective if not node["excluded"] else 0,
            value_weight=parent_vw,
        )
        metrics_by_cluster[cid] = m

        valid_samples = [s for s in node["samples"] if s in node["member_set"]]
        if len(valid_samples) < 5:
            for c_id in conv_ids:
                if c_id not in valid_samples:
                    valid_samples.append(c_id)
                if len(valid_samples) >= 5:
                    break
        samples_by_cluster[cid] = valid_samples[:5]

        is_tail = (
            not node["excluded"]
            and active_l1_count > 1
            and (node["is_outlier"] or m.share < tail_threshold)
        )
        if node["is_outlier"]:
            outlier_cluster_ids.add(cid)

        node_read = ClusterNodeRead(
            id=cid,
            level=1,
            parent_id=node["parent_id"],
            label=node["label"],
            description=node["description"],
            size=m.size,
            effective_size=m.effective_size,
            share=m.share,
            success_rate=m.success_rate,
            partial_rate=m.partial_rate,
            failure_rate=m.failure_rate,
            unknown_rate=m.unknown_rate,
            dsat_rate=m.dsat_rate,
            dsat_coeff=m.dsat_coeff,
            signal_breakdown=m.signal_breakdown,
            failure_breakdown=m.failure_breakdown,
            sample_conversation_ids=samples_by_cluster[cid],
            value_weight=parent_vw,
            is_other=is_tail,
            is_outlier=node["is_outlier"],
            excluded=node["excluded"],
        )
        l1_reads[cid] = node_read
        all_nodes_by_id[cid] = node_read

        if is_tail:
            other_children.append(node_read)
            other_member_ids.extend(conv_ids)

    # 构建 L2 树（仅挂入非「其他」折叠的 L1 簇，同时 L2 指标汇总其全部非排除子簇）
    level2_reads: list[ClusterNodeRead] = []
    children_by_l2_all: dict[str, list[ClusterNodeRead]] = {l2_id: [] for l2_id in l2_map}
    for l1_read in l1_reads.values():
        if l1_read.parent_id in children_by_l2_all:
            children_by_l2_all[l1_read.parent_id].append(l1_read)

    for l2_id, l2_node in l2_map.items():
        if l2_node["excluded"] and not include_excluded:
            continue
        all_children = children_by_l2_all.get(l2_id, [])
        active_children = [ch for ch in all_children if not ch.excluded]
        if not active_children and not l2_node["excluded"]:
            # 被 merge/move 清空的空大类不在看板主树展示
            continue

        l2_conv_ids: list[str] = []
        seen_l2: set[str] = set()
        for ch in active_children:
            for c_id in members_by_cluster.get(ch.id, []):
                if c_id not in seen_l2:
                    seen_l2.add(c_id)
                    l2_conv_ids.append(c_id)

        members_by_cluster[l2_id] = l2_conv_ids
        l2_labels = [labels_by_conv[c] for c in l2_conv_ids if c in labels_by_conv]
        m2 = compute_cluster_metrics(
            l2_labels,
            total_effective_conversations=total_effective,
            value_weight=float(l2_node["value_weight"]),
        )
        metrics_by_cluster[l2_id] = m2

        l2_samples: list[str] = []
        for ch in sorted(active_children, key=lambda item: (-item.size, item.id)):
            for scid in ch.sample_conversation_ids[:2]:
                if scid not in l2_samples and len(l2_samples) < 5:
                    l2_samples.append(scid)
        samples_by_cluster[l2_id] = l2_samples or l2_conv_ids[:5]

        visible_children = sorted(
            [ch for ch in all_children if not ch.is_other],
            key=lambda item: (-item.size, item.id),
        )
        l2_read = ClusterNodeRead(
            id=l2_id,
            level=2,
            parent_id=None,
            label=l2_node["label"],
            description=l2_node["description"],
            size=m2.size,
            effective_size=m2.effective_size,
            share=m2.share,
            success_rate=m2.success_rate,
            partial_rate=m2.partial_rate,
            failure_rate=m2.failure_rate,
            unknown_rate=m2.unknown_rate,
            dsat_rate=m2.dsat_rate,
            dsat_coeff=m2.dsat_coeff,
            signal_breakdown=m2.signal_breakdown,
            failure_breakdown=m2.failure_breakdown,
            sample_conversation_ids=samples_by_cluster[l2_id],
            value_weight=float(l2_node["value_weight"]),
            excluded=l2_node["excluded"],
            children=visible_children,
        )
        all_nodes_by_id[l2_id] = l2_read
        if visible_children or l2_node["excluded"]:
            level2_reads.append(l2_read)

    level2_reads.sort(key=lambda item: (-item.size, item.id))

    other_labels = [labels_by_conv[c] for c in other_member_ids if c in labels_by_conv]
    other_metrics = compute_cluster_metrics(
        other_labels,
        total_effective_conversations=total_effective,
    )
    other_bucket = OtherBucketRead(
        size=other_metrics.size,
        effective_size=other_metrics.effective_size,
        share=other_metrics.share,
        failure_rate=other_metrics.failure_rate,
        dsat_rate=other_metrics.dsat_rate,
        children=sorted(other_children, key=lambda item: (-item.size, item.id)),
    )

    override_reads = [
        ClusterOverrideRead(
            id=ov.id,
            kind=ov.kind,  # type: ignore[arg-type]
            source_cluster_id=ov.source_cluster_id,
            target_cluster_id=ov.target_cluster_id,
            conversation_id=ov.conversation_id,
            payload=ov.payload,
            note=ov.note,
            created_at=ov.created_at,
        )
        for ov in overrides
    ]

    resp = EffectiveClusterTreeResponse(
        job_id=job_id,
        total_conversations=len(active_conv_ids),
        total_effective_conversations=total_effective,
        l2_count=len(level2_reads),
        l1_count=sum(1 for r in l1_reads.values() if not r.excluded),
        excluded_cluster_ids=sorted(excluded_ids),
        level2=level2_reads,
        other_bucket=other_bucket,
        overrides=override_reads,
    )
    return EffectiveComputation(
        response=resp,
        members_by_cluster=members_by_cluster,
        metrics_by_cluster=metrics_by_cluster,
        samples_by_cluster=samples_by_cluster,
        outlier_cluster_ids=outlier_cluster_ids,
        all_nodes_by_id=all_nodes_by_id,
        labels_by_conv=labels_by_conv,
        probs_by_conv=probs_by_conv,
        valid_l1_ids=set(l1_map.keys()),
        valid_l2_ids=set(l2_map.keys()),
        excluded_ids=excluded_ids,
    )


def effective_tree(
    db: Session,
    job_id: str,
    *,
    include_excluded: bool = False,
) -> EffectiveClusterTreeResponse:
    """获取经过全部 cluster_overrides 叠加后的有效意图簇树（默认复用物化快速路径）。"""
    if not include_excluded:
        return effective_tree_fast_stats(db, job_id)
    return compute_effective_state(db, job_id, include_excluded=True).response


def effective_tree_fast_stats(
    db: Session,
    job_id: str,
) -> EffectiveClusterTreeResponse:
    """看板只读快速路径：优先复用物化 cluster_stats + 拓扑重放（1万条 < 50ms）。"""
    job = _require_job(db, job_id)
    cfg = job.config or {}
    c_cfg = cfg.get("clustering") if isinstance(cfg.get("clustering"), dict) else {}
    tail_threshold = float((c_cfg or {}).get("tail_share_threshold", 0.005))
    configured_outliers = set(cfg.get("outlier_cluster_ids") or [])

    clusters = list(
        db.scalars(
            select(Cluster)
            .where(Cluster.job_id == job_id)
            .order_by(Cluster.created_at.asc(), Cluster.id.asc())
        ).all()
    )
    stats_rows = list(
        db.scalars(select(ClusterStat).where(ClusterStat.job_id == job_id)).all()
    )
    overrides = list(
        db.scalars(
            select(ClusterOverride)
            .where(ClusterOverride.job_id == job_id)
            .order_by(ClusterOverride.created_at.asc(), ClusterOverride.id.asc())
        ).all()
    )

    if not clusters or not stats_rows:
        return compute_effective_state(db, job_id, include_excluded=False).response

    stats_by_cid = {st.cluster_id: st for st in stats_rows}
    l2_map: dict[str, dict[str, Any]] = {}
    l1_map: dict[str, dict[str, Any]] = {}
    for c in clusters:
        if c.level == 2:
            l2_map[c.id] = {
                "id": c.id,
                "label": c.label,
                "description": c.description,
                "excluded": False,
            }
        else:
            l1_map[c.id] = {
                "id": c.id,
                "parent_id": c.parent_id,
                "label": c.label,
                "description": c.description,
                "is_outlier": c.id in configured_outliers,
                "excluded": False,
            }

    for ov in overrides:
        kind = ov.kind
        payload = ov.payload or {}
        if kind == "rename":
            target_id = ov.source_cluster_id or ov.target_cluster_id
            new_name = str(payload.get("name") or "").strip()
            new_desc = payload.get("description")
            if target_id in l1_map:
                if new_name:
                    l1_map[target_id]["label"] = new_name
                if isinstance(new_desc, str):
                    l1_map[target_id]["description"] = new_desc
            elif target_id in l2_map:
                if new_name:
                    l2_map[target_id]["label"] = new_name
                if isinstance(new_desc, str):
                    l2_map[target_id]["description"] = new_desc
        elif kind == "merge":
            src = ov.source_cluster_id
            dst = ov.target_cluster_id
            if src in l1_map and dst in l1_map and src != dst:
                l1_map.pop(src)
                if payload.get("name"):
                    l1_map[dst]["label"] = str(payload["name"]).strip()
            elif src in l2_map and dst in l2_map and src != dst:
                l2_map.pop(src)
                for l1 in l1_map.values():
                    if l1["parent_id"] == src:
                        l1["parent_id"] = dst
                if payload.get("name"):
                    l2_map[dst]["label"] = str(payload["name"]).strip()
        elif kind == "move":
            if ov.conversation_id is None and ov.source_cluster_id in l1_map:
                if ov.target_cluster_id in l2_map:
                    l1_map[ov.source_cluster_id]["parent_id"] = ov.target_cluster_id
        elif kind == "exclude":
            target_id = ov.source_cluster_id
            if target_id in l1_map:
                l1_map[target_id]["excluded"] = True
            elif target_id in l2_map:
                l2_map[target_id]["excluded"] = True
                for l1 in l1_map.values():
                    if l1["parent_id"] == target_id:
                        l1["excluded"] = True

    active_l1 = [n for n in l1_map.values() if not n["excluded"]]
    if any(n["id"] not in stats_by_cid for n in active_l1):
        return effective_tree(db, job_id, include_excluded=False)

    excluded_ids = sorted(
        {cid for cid, n in l1_map.items() if n["excluded"]}
        | {cid for cid, n in l2_map.items() if n["excluded"]}
    )

    total_convs = 0
    total_eff = 0
    other_children: list[ClusterNodeRead] = []
    l1_reads: dict[str, ClusterNodeRead] = {}
    children_by_l2: dict[str, list[ClusterNodeRead]] = {l2_id: [] for l2_id in l2_map}

    for node in active_l1:
        cid = node["id"]
        st = stats_by_cid[cid]
        eff_sz = max(0, round(st.size * (1.0 - st.unknown_rate)))
        total_convs += st.size
        total_eff += eff_sz
        dsat_coeff = round(min(2.0, 1.0 + max(0.0, st.dsat_rate)), 6)
        is_tail = len(active_l1) > 1 and (node["is_outlier"] or st.share < tail_threshold)
        l1_read = ClusterNodeRead(
            id=cid,
            level=1,
            parent_id=node["parent_id"],
            label=node["label"],
            description=node["description"],
            size=st.size,
            effective_size=eff_sz,
            share=st.share,
            success_rate=st.success_rate,
            partial_rate=st.partial_rate,
            failure_rate=st.failure_rate,
            unknown_rate=st.unknown_rate,
            dsat_rate=st.dsat_rate,
            dsat_coeff=dsat_coeff,
            signal_breakdown=dict(st.signal_breakdown or {}),
            failure_breakdown=dict(st.failure_breakdown or {}),
            sample_conversation_ids=list(st.sample_conversation_ids or []),
            value_weight=st.value_weight,
            is_other=is_tail,
            is_outlier=node["is_outlier"],
            excluded=False,
        )
        l1_reads[cid] = l1_read
        if is_tail:
            other_children.append(l1_read)
        if node["parent_id"] in children_by_l2:
            children_by_l2[node["parent_id"]].append(l1_read)

    level2_reads: list[ClusterNodeRead] = []
    for l2_id, l2_node in l2_map.items():
        if l2_node["excluded"]:
            continue
        all_ch = children_by_l2.get(l2_id, [])
        if not all_ch:
            continue
        visible_ch = sorted([c for c in all_ch if not c.is_other], key=lambda x: (-x.size, x.id))
        if not visible_ch:
            continue

        st2 = stats_by_cid.get(l2_id)
        if st2 is not None:
            l2_size = st2.size
            l2_eff = max(0, round(st2.size * (1.0 - st2.unknown_rate)))
            l2_share = st2.share
            l2_succ = st2.success_rate
            l2_part = st2.partial_rate
            l2_fail = st2.failure_rate
            l2_unk = st2.unknown_rate
            l2_dsat = st2.dsat_rate
            l2_sig = dict(st2.signal_breakdown or {})
            l2_fbrk = dict(st2.failure_breakdown or {})
            l2_samples = list(st2.sample_conversation_ids or [])
            l2_vw = st2.value_weight
        else:
            l2_size = sum(c.size for c in all_ch)
            l2_eff = sum(c.effective_size for c in all_ch)
            l2_share = round(l2_eff / total_eff, 6) if total_eff > 0 else 0.0
            l2_succ = 0.0
            l2_part = 0.0
            l2_fail = 0.0
            l2_unk = 0.0
            l2_dsat = 0.0
            l2_sig = {}
            l2_fbrk = {}
            l2_samples = []
            l2_vw = 3.0

        level2_reads.append(
            ClusterNodeRead(
                id=l2_id,
                level=2,
                parent_id=None,
                label=l2_node["label"],
                description=l2_node["description"],
                size=l2_size,
                effective_size=l2_eff,
                share=l2_share,
                success_rate=l2_succ,
                partial_rate=l2_part,
                failure_rate=l2_fail,
                unknown_rate=l2_unk,
                dsat_rate=l2_dsat,
                dsat_coeff=round(min(2.0, 1.0 + max(0.0, l2_dsat)), 6),
                signal_breakdown=l2_sig,
                failure_breakdown=l2_fbrk,
                sample_conversation_ids=l2_samples,
                value_weight=l2_vw,
                excluded=False,
                children=visible_ch,
            )
        )

    level2_reads.sort(key=lambda item: (-item.size, item.id))

    other_size = sum(c.size for c in other_children)
    other_eff = sum(c.effective_size for c in other_children)
    if other_size > 0:
        other_fail = round(
            sum(c.failure_rate * c.size for c in other_children) / other_size, 6
        )
        other_dsat = round(
            sum(c.dsat_rate * c.size for c in other_children) / other_size, 6
        )
    else:
        other_fail = 0.0
        other_dsat = 0.0
    other_bucket = OtherBucketRead(
        size=other_size,
        effective_size=other_eff,
        share=round(other_eff / total_eff, 6) if total_eff > 0 else 0.0,
        failure_rate=other_fail,
        dsat_rate=other_dsat,
        children=sorted(other_children, key=lambda item: (-item.size, item.id)),
    )

    override_reads = [
        ClusterOverrideRead(
            id=ov.id,
            kind=ov.kind,  # type: ignore[arg-type]
            source_cluster_id=ov.source_cluster_id,
            target_cluster_id=ov.target_cluster_id,
            conversation_id=ov.conversation_id,
            payload=ov.payload,
            note=ov.note,
            created_at=ov.created_at,
        )
        for ov in overrides
    ]

    return EffectiveClusterTreeResponse(
        job_id=job_id,
        total_conversations=total_convs,
        total_effective_conversations=total_eff,
        l2_count=len(level2_reads),
        l1_count=len(l1_reads),
        excluded_cluster_ids=excluded_ids,
        level2=level2_reads,
        other_bucket=other_bucket,
        overrides=override_reads,
    )


def _build_sample_cards_from_db(
    db: Session,
    job_id: str,
    sample_ids: list[str],
) -> list[ClusterSampleConversation]:
    """仅按代表样本 ID（最多 5 条）做精准 IN 查询，避免全量拉取 1 万条标签。"""
    if not sample_ids:
        return []
    label_rows = db.execute(
        select(
            Label.conversation_id,
            Label.task_summary,
            Label.outcome,
            Label.failure_types,
            Label.signals,
            Label.evidence,
        ).where(Label.job_id == job_id, Label.conversation_id.in_(sample_ids))
    ).all()
    lbl_map = {r[0]: r for r in label_rows}
    prob_rows = db.execute(
        select(ClusterMember.conversation_id, ClusterMember.membership_prob).where(
            ClusterMember.job_id == job_id,
            ClusterMember.conversation_id.in_(sample_ids),
        )
    ).all()
    prob_map = {cid: float(prob) for cid, prob in prob_rows}

    cards: list[ClusterSampleConversation] = []
    for cid in sample_ids:
        row = lbl_map.get(cid)
        if row is None:
            continue
        cards.append(
            ClusterSampleConversation(
                conversation_id=cid,
                task_summary=row[1],
                outcome=row[2],
                failure_types=list(row[3] or []),
                signals=list(row[4] or []),
                evidence=row[5],
                membership_prob=prob_map.get(cid, 1.0),
            )
        )
    return cards


def get_cluster_detail(
    db: Session,
    job_id: str,
    cluster_id: str,
) -> ClusterDetailResponse:
    """获取单个有效簇（含虚拟「其他」桶）的统计详情与代表样本（优先走物化快路径）。"""
    fast_tree = effective_tree_fast_stats(db, job_id)

    if cluster_id == "__other__":
        ob = fast_tree.other_bucket
        other_node = ClusterNodeRead(
            id="__other__",
            level=1,
            parent_id=None,
            label=ob.label,
            description="占比低于 0.5% 的长尾小簇与聚类噪声集合，可展开查看底层子簇。",
            size=ob.size,
            effective_size=ob.effective_size,
            share=ob.share,
            failure_rate=ob.failure_rate,
            dsat_rate=ob.dsat_rate,
            is_other=True,
            children=ob.children,
        )
        sample_ids: list[str] = []
        for ch in ob.children:
            for scid in ch.sample_conversation_ids:
                if scid not in sample_ids:
                    sample_ids.append(scid)
                if len(sample_ids) >= 5:
                    break
            if len(sample_ids) >= 5:
                break
        return ClusterDetailResponse(
            job_id=job_id,
            cluster=other_node,
            parent_label=None,
            samples=_build_sample_cards_from_db(db, job_id, sample_ids),
            children_clusters=ob.children,
        )

    fast_nodes: dict[str, ClusterNodeRead] = {}
    for g in fast_tree.level2:
        fast_nodes[g.id] = g
        for ch in g.children:
            fast_nodes[ch.id] = ch
    for ch in fast_tree.other_bucket.children:
        fast_nodes[ch.id] = ch

    fast_node = fast_nodes.get(cluster_id)
    if fast_node is not None:
        parent_label = (
            fast_nodes[fast_node.parent_id].label
            if fast_node.parent_id and fast_node.parent_id in fast_nodes
            else None
        )
        return ClusterDetailResponse(
            job_id=job_id,
            cluster=fast_node,
            parent_label=parent_label,
            samples=_build_sample_cards_from_db(db, job_id, fast_node.sample_conversation_ids),
            children_clusters=fast_node.children,
        )

    # 若目标为已被 exclude 隐藏的历史簇，回退轻量全量重算
    state = compute_effective_state(db, job_id, include_excluded=True)
    node = state.all_nodes_by_id.get(cluster_id)
    if node is None:
        raise AppError(
            code="E_CLUSTER_NOT_FOUND",
            message=f"未找到簇：{cluster_id}",
            status_code=404,
            details={"job_id": job_id, "cluster_id": cluster_id},
        )

    parent_label = None
    if node.parent_id and node.parent_id in state.all_nodes_by_id:
        parent_label = state.all_nodes_by_id[node.parent_id].label

    samples = _build_sample_cards(node.sample_conversation_ids, state)
    return ClusterDetailResponse(
        job_id=job_id,
        cluster=node,
        parent_label=parent_label,
        samples=samples,
        children_clusters=node.children,
    )


def _build_sample_cards(
    sample_ids: list[str],
    state: EffectiveComputation,
) -> list[ClusterSampleConversation]:
    cards: list[ClusterSampleConversation] = []
    for cid in sample_ids:
        lb = state.labels_by_conv.get(cid)
        if lb is None:
            continue
        cards.append(
            ClusterSampleConversation(
                conversation_id=cid,
                task_summary=lb.task_summary,
                outcome=lb.outcome,
                failure_types=list(lb.failure_types or []),
                signals=list(lb.signals or []),
                evidence=lb.evidence,
                membership_prob=state.probs_by_conv.get(cid, 1.0),
            )
        )
    return cards


def has_membership_overrides(db: Session, job_id: str) -> bool:
    """判断任务是否存在会改变会话隶属关系的 merge / move 叠加操作。"""
    found = db.scalar(
        select(ClusterOverride.id)
        .where(
            ClusterOverride.job_id == job_id,
            ClusterOverride.kind.in_(["merge", "move"]),
        )
        .limit(1)
    )
    return found is not None


def list_cluster_conversations(
    db: Session,
    job_id: str,
    cluster_id: str,
    *,
    page: int = 1,
    size: int = 50,
    outcome: str | None = None,
    failure_type: str | None = None,
    signal: str | None = None,
    has_signal: bool = False,
    q: str | None = None,
) -> ClusterConversationListResponse:
    """分页检索指定有效簇（L1/L2/__other__）下的已打标会话列表。"""
    # 快路径：无 merge/move 成员变更时，仅查询目标簇成员而非加载全站 1 万条标签
    if not has_membership_overrides(db, job_id):
        fast_tree = effective_tree_fast_stats(db, job_id)
        target_l1_ids: list[str] = []
        if cluster_id == "__other__":
            target_l1_ids = [ch.id for ch in fast_tree.other_bucket.children]
        else:
            matched_l2 = next((g for g in fast_tree.level2 if g.id == cluster_id), None)
            if matched_l2 is not None:
                target_l1_ids = [ch.id for ch in matched_l2.children]
                # 包含同父大类下被折叠进「其他」的底层子簇
                target_l1_ids.extend(
                    ch.id
                    for ch in fast_tree.other_bucket.children
                    if ch.parent_id == cluster_id
                )
            else:
                exists_cl = db.scalar(
                    select(Cluster.id).where(Cluster.job_id == job_id, Cluster.id == cluster_id)
                )
                if exists_cl is not None:
                    target_l1_ids = [cluster_id]
                else:
                    raise AppError(
                        code="E_CLUSTER_NOT_FOUND",
                        message=f"未找到簇：{cluster_id}",
                        status_code=404,
                        details={"job_id": job_id, "cluster_id": cluster_id},
                    )

        member_rows = (
            db.execute(
                select(
                    ClusterMember.conversation_id,
                    ClusterMember.membership_prob,
                    ClusterMember.is_outlier,
                ).where(
                    ClusterMember.job_id == job_id,
                    ClusterMember.cluster_id.in_(target_l1_ids),
                )
            ).all()
            if target_l1_ids
            else []
        )
        ordered_cids: list[str] = []
        seen_cids: set[str] = set()
        prob_map: dict[str, float] = {}
        outlier_set: set[str] = set()
        for cid, prob, is_out in member_rows:
            if cid not in seen_cids:
                seen_cids.add(cid)
                ordered_cids.append(cid)
            prob_map[cid] = float(prob)
            if is_out:
                outlier_set.add(cid)

        q_low = (q or "").strip().lower()
        need_in_mem_filter = bool(failure_type or signal or has_signal or q_low)
        if not need_in_mem_filter and ordered_cids:
            # 纯 SQL 过滤与分页，仅取当页 50 条
            filtered_cids: list[str] = []
            for start in range(0, len(ordered_cids), 800):
                chunk = ordered_cids[start : start + 800]
                stmt = select(Label.conversation_id).where(
                    Label.job_id == job_id,
                    Label.conversation_id.in_(chunk),
                )
                if outcome:
                    stmt = stmt.where(Label.outcome == outcome)
                hit_set = set(db.scalars(stmt).all())
                filtered_cids.extend(c for c in chunk if c in hit_set)
            total = len(filtered_cids)
            offset = max(0, (page - 1) * size)
            page_cids = filtered_cids[offset : offset + size]
            page_labels_map: dict[str, tuple[Any, ...]] = {}
            if page_cids:
                for row in db.execute(
                    select(
                        Label.conversation_id,
                        Label.task_summary,
                        Label.domain,
                        Label.outcome,
                        Label.failure_types,
                        Label.signals,
                        Label.evidence,
                        Label.confidence,
                    ).where(Label.job_id == job_id, Label.conversation_id.in_(page_cids))
                ).all():
                    page_labels_map[row[0]] = row
            conv_meta_fast: dict[str, tuple[str, int]] = {}
            if page_cids:
                for cid, src_id, turns in db.execute(
                    select(Conversation.id, Conversation.source_id, Conversation.turn_count).where(
                        Conversation.id.in_(page_cids)
                    )
                ).all():
                    conv_meta_fast[cid] = (src_id, turns)
            items_fast = [
                ClusterConversationItem(
                    conversation_id=cid,
                    source_id=conv_meta_fast.get(cid, (cid, 0))[0],
                    turn_count=conv_meta_fast.get(cid, (cid, 0))[1],
                    task_summary=page_labels_map[cid][1],
                    domain=page_labels_map[cid][2],
                    outcome=page_labels_map[cid][3],
                    failure_types=list(page_labels_map[cid][4] or []),
                    signals=list(page_labels_map[cid][5] or []),
                    evidence=page_labels_map[cid][6],
                    confidence=page_labels_map[cid][7],
                    membership_prob=prob_map.get(cid, 1.0),
                    is_outlier=cid in outlier_set,
                )
                for cid in page_cids
                if cid in page_labels_map
            ]
            return ClusterConversationListResponse(
                job_id=job_id,
                cluster_id=cluster_id,
                items=items_fast,
                total=total,
                page=page,
                size=size,
            )

        # 有 JSON 字段或文本检索时，仅加载当前目标簇的轻量标签列
        lbl_map_target: dict[str, _LabelLite] = {}
        for start in range(0, len(ordered_cids), 800):
            chunk = ordered_cids[start : start + 800]
            stmt_l = select(
                Label.conversation_id,
                Label.outcome,
                Label.failure_types,
                Label.signals,
                Label.task_summary,
                Label.domain,
                Label.evidence,
                Label.confidence,
            ).where(Label.job_id == job_id, Label.conversation_id.in_(chunk))
            if outcome:
                stmt_l = stmt_l.where(Label.outcome == outcome)
            for (
                cid,
                l_outcome,
                l_ft,
                l_sig,
                l_sum,
                l_dom,
                l_ev,
                l_conf,
            ) in db.execute(stmt_l).all():
                lbl_map_target[cid] = _LabelLite(
                    conversation_id=cid,
                    outcome=l_outcome,
                    failure_types=list(l_ft or []),
                    signals=list(l_sig or []),
                    task_summary=l_sum,
                    domain=l_dom,
                    evidence=l_ev,
                    confidence=l_conf,
                )

        filtered_fast: list[tuple[str, _LabelLite]] = []
        for cid in ordered_cids:
            lb = lbl_map_target.get(cid)
            if lb is None:
                continue
            if failure_type and failure_type not in lb.failure_types:
                continue
            if signal and signal not in lb.signals:
                continue
            if has_signal and not lb.signals:
                continue
            if q_low and q_low not in lb.task_summary.lower() and q_low not in lb.evidence.lower():
                continue
            filtered_fast.append((cid, lb))

        total = len(filtered_fast)
        offset = max(0, (page - 1) * size)
        page_slice_f = filtered_fast[offset : offset + size]
        page_cids_f = [cid for cid, _ in page_slice_f]
        conv_meta_f: dict[str, tuple[str, int]] = {}
        if page_cids_f:
            for cid, src_id, turns in db.execute(
                select(Conversation.id, Conversation.source_id, Conversation.turn_count).where(
                    Conversation.id.in_(page_cids_f)
                )
            ).all():
                conv_meta_f[cid] = (src_id, turns)
        return ClusterConversationListResponse(
            job_id=job_id,
            cluster_id=cluster_id,
            items=[
                ClusterConversationItem(
                    conversation_id=cid,
                    source_id=conv_meta_f.get(cid, (cid, 0))[0],
                    turn_count=conv_meta_f.get(cid, (cid, 0))[1],
                    task_summary=lb.task_summary,
                    domain=lb.domain,
                    outcome=lb.outcome,
                    failure_types=lb.failure_types,
                    signals=lb.signals,
                    evidence=lb.evidence,
                    confidence=lb.confidence,
                    membership_prob=prob_map.get(cid, 1.0),
                    is_outlier=cid in outlier_set,
                )
                for cid, lb in page_slice_f
            ],
            total=total,
            page=page,
            size=size,
        )

    state = compute_effective_state(db, job_id, include_excluded=True)

    if cluster_id == "__other__":
        conv_ids: list[str] = []
        seen: set[str] = set()
        for ch in state.response.other_bucket.children:
            for cid in state.members_by_cluster.get(ch.id, []):
                if cid not in seen:
                    seen.add(cid)
                    conv_ids.append(cid)
    elif cluster_id in state.members_by_cluster:
        conv_ids = list(state.members_by_cluster[cluster_id])
    else:
        raise AppError(
            code="E_CLUSTER_NOT_FOUND",
            message=f"未找到簇：{cluster_id}",
            status_code=404,
            details={"job_id": job_id, "cluster_id": cluster_id},
        )

    filtered: list[tuple[str, _LabelLite]] = []
    q_low = (q or "").strip().lower()
    for cid in conv_ids:
        lb = state.labels_by_conv.get(cid)
        if lb is None:
            continue
        if outcome and lb.outcome != outcome:
            continue
        if failure_type and failure_type not in (lb.failure_types or []):
            continue
        if signal and signal not in (lb.signals or []):
            continue
        if has_signal and not (lb.signals or []):
            continue
        if q_low and q_low not in lb.task_summary.lower() and q_low not in lb.evidence.lower():
            continue
        filtered.append((cid, lb))

    total = len(filtered)
    offset = max(0, (page - 1) * size)
    page_slice = filtered[offset : offset + size]
    page_cids = [cid for cid, _ in page_slice]

    conv_meta: dict[str, Conversation] = {}
    if page_cids:
        for conv in db.scalars(select(Conversation).where(Conversation.id.in_(page_cids))).all():
            conv_meta[conv.id] = conv

    outlier_conv_set: set[str] = set()
    for ocid in state.outlier_cluster_ids:
        outlier_conv_set.update(state.members_by_cluster.get(ocid, []))

    items: list[ClusterConversationItem] = []
    for cid, lb in page_slice:
        conv = conv_meta.get(cid)
        items.append(
            ClusterConversationItem(
                conversation_id=cid,
                source_id=conv.source_id if conv else cid,
                turn_count=conv.turn_count if conv else 0,
                task_summary=lb.task_summary,
                domain=lb.domain,
                outcome=lb.outcome,
                failure_types=list(lb.failure_types or []),
                signals=list(lb.signals or []),
                evidence=lb.evidence,
                confidence=lb.confidence,
                membership_prob=state.probs_by_conv.get(cid, 1.0),
                is_outlier=cid in outlier_conv_set,
            )
        )

    return ClusterConversationListResponse(
        job_id=job_id,
        cluster_id=cluster_id,
        items=items,
        total=total,
        page=page,
        size=size,
    )


def get_cluster_stability(
    db: Session,
    job_id: str,
    *,
    compare_job_id: str | None = None,
) -> ClusterStabilityResponse:
    """计算同一 job（自比 1.0）或同数据集下两次任务聚类结果的 ARI 稳定性。"""
    _require_job(db, job_id)
    target_id = compare_job_id or job_id
    _require_job(db, target_id)

    m_a = {
        m.conversation_id: m.cluster_id
        for m in db.scalars(select(ClusterMember).where(ClusterMember.job_id == job_id)).all()
    }
    m_b = {
        m.conversation_id: m.cluster_id
        for m in db.scalars(select(ClusterMember).where(ClusterMember.job_id == target_id)).all()
    }
    shared = sorted(set(m_a.keys()) & set(m_b.keys()))
    if len(shared) < 2:
        ari = 1.0 if m_a == m_b and len(shared) == len(m_a) else 0.0
    else:
        ari = round(
            float(adjusted_rand_score([m_a[c] for c in shared], [m_b[c] for c in shared])),
            6,
        )
    return ClusterStabilityResponse(
        job_id=job_id,
        compare_job_id=target_id,
        ari=ari,
        shared_conversations=len(shared),
    )
