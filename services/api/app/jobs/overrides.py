"""人工干预叠加写服务（写入 cluster_overrides 并同步刷新 cluster_stats 物化表）。

遵循 01_开发架构_见微.md 硬约束：
- 绝不修改机器产出的 clusters 与 cluster_members 表；
- 所有修正按序写入 cluster_overrides，经 effective_tree 重算后同步 cluster_stats。
"""

import uuid

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.jobs.guards import ensure_job_writable
from app.models.analysis import ClusterOverride, ClusterStat
from app.models.job import Job
from app.query.clusters import compute_effective_state
from app.schemas.clusters import ClusterOverrideCreateRequest, EffectiveClusterTreeResponse


def _materialize_from_effective_state(
    db: Session,
    job_id: str,
    post_state,
) -> None:
    """按最新有效簇树全量同步刷新 cluster_stats 物化表。"""
    db.execute(delete(ClusterStat).where(ClusterStat.job_id == job_id))
    stat_rows: list[ClusterStat] = []
    for cluster_id, m in post_state.metrics_by_cluster.items():
        stat_rows.append(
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
                sample_conversation_ids=post_state.samples_by_cluster.get(cluster_id, []),
                value_weight=m.value_weight,
            )
        )
    if stat_rows:
        db.add_all(stat_rows)


def apply_cluster_override(
    db: Session,
    job_id: str,
    payload: ClusterOverrideCreateRequest,
) -> EffectiveClusterTreeResponse:
    """校验并持久化一条人工干预指令，随即同步更新 cluster_stats 并返回最新有效簇树。"""
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )
    ensure_job_writable(job)

    pre_state = compute_effective_state(db, job_id, include_excluded=True)
    all_valid_clusters = pre_state.valid_l1_ids | pre_state.valid_l2_ids

    if payload.kind == "rename":
        target_id = payload.source_cluster_id or payload.target_cluster_id
        new_name = str((payload.payload or {}).get("name") or "").strip()
        if not target_id or target_id not in all_valid_clusters:
            raise AppError(
                code="E_CLUSTER_NOT_FOUND",
                message="重命名操作必须指定有效的目标簇",
                status_code=404,
            )
        if not new_name:
            raise AppError(
                code="E_INVALID_OVERRIDE",
                message="簇的新名称不能为空",
                status_code=400,
            )

    elif payload.kind == "merge":
        src = payload.source_cluster_id
        dst = payload.target_cluster_id
        if not src or not dst or src == dst:
            raise AppError(
                code="E_INVALID_OVERRIDE",
                message="合并操作必须指定两个不同的簇",
                status_code=400,
            )
        both_l1 = src in pre_state.valid_l1_ids and dst in pre_state.valid_l1_ids
        both_l2 = src in pre_state.valid_l2_ids and dst in pre_state.valid_l2_ids
        if not (both_l1 or both_l2):
            raise AppError(
                code="E_INVALID_OVERRIDE",
                message="仅支持同层级且未合并的簇进行合并",
                status_code=400,
                details={"source_cluster_id": src, "target_cluster_id": dst},
            )

    elif payload.kind == "move":
        if payload.conversation_id:
            if payload.target_cluster_id not in pre_state.valid_l1_ids:
                raise AppError(
                    code="E_INVALID_OVERRIDE",
                    message="移动单条会话时必须指定有效的一级目标簇",
                    status_code=400,
                )
        elif not (
            payload.source_cluster_id in pre_state.valid_l1_ids
            and payload.target_cluster_id in pre_state.valid_l2_ids
        ):
            raise AppError(
                code="E_INVALID_OVERRIDE",
                message="移动操作需指定会话与一级目标簇，或指定一级簇与二级大类",
                status_code=400,
            )

    elif payload.kind == "exclude":
        if not payload.source_cluster_id or payload.source_cluster_id not in all_valid_clusters:
            raise AppError(
                code="E_CLUSTER_NOT_FOUND",
                message="排除操作必须指定有效的簇",
                status_code=404,
            )

    ov = ClusterOverride(
        id=f"cov_{uuid.uuid4().hex[:12]}",
        job_id=job_id,
        kind=payload.kind,
        source_cluster_id=payload.source_cluster_id,
        target_cluster_id=payload.target_cluster_id,
        conversation_id=payload.conversation_id,
        payload=payload.payload or {},
        note=payload.note,
    )
    db.add(ov)
    db.flush()

    post_state = compute_effective_state(db, job_id, include_excluded=False)
    _materialize_from_effective_state(db, job_id, post_state)
    db.commit()

    return post_state.response


def revoke_cluster_override(
    db: Session,
    job_id: str,
    override_id: str,
) -> EffectiveClusterTreeResponse:
    """撤销并删除指定人工干预记录，随即重算并同步刷新 cluster_stats 物化表。"""
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )
    ensure_job_writable(job)

    ov = db.get(ClusterOverride, override_id)
    if ov is None or ov.job_id != job_id:
        raise AppError(
            code="E_OVERRIDE_NOT_FOUND",
            message=f"未找到干预记录：{override_id}",
            status_code=404,
            details={"job_id": job_id, "override_id": override_id},
        )

    db.delete(ov)
    db.flush()

    post_state = compute_effective_state(db, job_id, include_excluded=False)
    _materialize_from_effective_state(db, job_id, post_state)
    db.commit()

    return post_state.response
