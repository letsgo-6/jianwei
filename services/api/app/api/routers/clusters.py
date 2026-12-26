"""意图簇树查询、簇详情、会话下钻与人工叠加修正接口（L4 路由层只调 query / overrides）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.jobs.overrides import apply_cluster_override, revoke_cluster_override
from app.query.clusters import (
    effective_tree,
    get_cluster_detail,
    get_cluster_stability,
    list_cluster_conversations,
)
from app.schemas.clusters import (
    ClusterConversationListResponse,
    ClusterDetailResponse,
    ClusterOverrideCreateRequest,
    ClusterStabilityResponse,
    EffectiveClusterTreeResponse,
)

router = APIRouter(prefix="/jobs", tags=["clusters"])
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/{job_id}/clusters", response_model=EffectiveClusterTreeResponse)
def get_job_clusters(
    job_id: str,
    db: DbSession,
    include_excluded: bool = Query(default=False),
) -> EffectiveClusterTreeResponse:
    """获取叠加人工修正后的有效意图簇树（L2 大类 + L1 簇 + 「其他」虚拟桶）。"""
    return effective_tree(db, job_id, include_excluded=include_excluded)


@router.get("/{job_id}/clusters/stability", response_model=ClusterStabilityResponse)
def get_job_cluster_stability(
    job_id: str,
    db: DbSession,
    compare_job_id: str | None = Query(default=None),
) -> ClusterStabilityResponse:
    """获取同参数重跑或两次任务间的 ARI 聚类稳定性指标。"""
    return get_cluster_stability(db, job_id, compare_job_id=compare_job_id)


@router.get("/{job_id}/clusters/{cluster_id}", response_model=ClusterDetailResponse)
def get_job_cluster_detail(
    job_id: str,
    cluster_id: str,
    db: DbSession,
) -> ClusterDetailResponse:
    """获取单个簇（含虚拟「其他」桶）的统计与代表样本摘要。"""
    return get_cluster_detail(db, job_id, cluster_id)


@router.get(
    "/{job_id}/clusters/{cluster_id}/conversations",
    response_model=ClusterConversationListResponse,
)
def get_job_cluster_conversations(
    job_id: str,
    cluster_id: str,
    db: DbSession,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    outcome: str | None = Query(default=None),
    failure_type: str | None = Query(default=None),
    signal: str | None = Query(default=None),
    has_signal: bool = Query(default=False),
    q: str | None = Query(default=None),
) -> ClusterConversationListResponse:
    """分页检索指定有效簇内的已打标会话列表。"""
    return list_cluster_conversations(
        db,
        job_id,
        cluster_id,
        page=page,
        size=size,
        outcome=outcome,
        failure_type=failure_type,
        signal=signal,
        has_signal=has_signal,
        q=q,
    )


@router.post("/{job_id}/clusters/overrides", response_model=EffectiveClusterTreeResponse)
def post_cluster_override(
    job_id: str,
    payload: ClusterOverrideCreateRequest,
    db: DbSession,
) -> EffectiveClusterTreeResponse:
    """新增重命名/合并/移动/排除修正记录并同步刷新 cluster_stats。"""
    return apply_cluster_override(db, job_id, payload)


@router.delete(
    "/{job_id}/clusters/overrides/{override_id}",
    response_model=EffectiveClusterTreeResponse,
)
def delete_cluster_override(
    job_id: str,
    override_id: str,
    db: DbSession,
) -> EffectiveClusterTreeResponse:
    """撤销指定人工叠加修正记录并重算物化 cluster_stats。"""
    return revoke_cluster_override(db, job_id, override_id)
