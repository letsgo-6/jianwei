"""分析层统一指标与物化统计计算（重导出 core/metrics 口径并写入 cluster_stats）。"""

import uuid
from collections.abc import Mapping, Sequence

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.metrics import (
    ClusterMetrics,
    LabelStatsLike,
    compute_cluster_metrics,
    compute_dsat_coeff,
    compute_dsat_rate,
    compute_failure_rate,
    compute_opportunity_score,
    compute_share,
)
from app.models.analysis import ClusterStat

__all__ = [
    "ClusterMetrics",
    "LabelStatsLike",
    "compute_cluster_metrics",
    "compute_dsat_coeff",
    "compute_dsat_rate",
    "compute_failure_rate",
    "compute_opportunity_score",
    "compute_share",
    "materialize_cluster_stats",
]


def materialize_cluster_stats(
    db: Session,
    *,
    job_id: str,
    cluster_member_ids: Mapping[str, Sequence[str]],
    labels_by_conv: Mapping[str, LabelStatsLike],
    sample_ids_by_cluster: Mapping[str, Sequence[str]] | None = None,
    value_weights: Mapping[str, float] | None = None,
) -> int:
    """将全部有效簇（含 L1 与 L2）的统计结果物化写入 cluster_stats 表。"""
    db.execute(delete(ClusterStat).where(ClusterStat.job_id == job_id))

    total_effective = sum(
        1 for lb in labels_by_conv.values() if lb.outcome != "无法判断"
    )
    sample_map = sample_ids_by_cluster or {}
    weights_map = value_weights or {}

    rows: list[ClusterStat] = []
    for cluster_id, conv_ids in cluster_member_ids.items():
        cluster_labels = [labels_by_conv[cid] for cid in conv_ids if cid in labels_by_conv]
        vw = float(weights_map.get(cluster_id, 3.0))
        m = compute_cluster_metrics(
            cluster_labels,
            total_effective_conversations=total_effective,
            value_weight=vw,
        )
        samples = list(sample_map.get(cluster_id) or list(conv_ids)[:5])[:5]
        rows.append(
            ClusterStat(
                id=f"cs_{uuid.uuid4().hex[:14]}",
                job_id=job_id,
                cluster_id=cluster_id,
                size=m.size,
                share=m.share,
                success_rate=m.success_rate,
                partial_rate=m.partial_rate,
                failure_rate=m.failure_rate,
                unknown_rate=m.unknown_rate,
                dsat_rate=m.dsat_rate,
                signal_breakdown=m.signal_breakdown,
                failure_breakdown=m.failure_breakdown,
                sample_conversation_ids=samples,
                value_weight=m.value_weight,
            )
        )

    if rows:
        db.add_all(rows)
    db.commit()
    return len(rows)
