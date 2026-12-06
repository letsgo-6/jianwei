"""B5 洞察看板、意图地图与失败分布热力图路由（L4 只做参数绑定与委托 query 层）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.query.insights import get_job_heatmap, get_job_map, get_job_overview
from app.schemas.insights import JobHeatmapResponse, JobMapResponse, JobOverviewResponse

router = APIRouter(prefix="/jobs", tags=["insights"])
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/{job_id}/overview", response_model=JobOverviewResponse)
def get_overview(job_id: str, db: DbSession) -> JobOverviewResponse:
    """获取任务洞察看板首屏聚合视图（KPI / Treemap / Heatmap / 不满信号 / 脱敏说明）。"""
    return get_job_overview(db, job_id)


@router.get("/{job_id}/map", response_model=JobMapResponse)
def get_map(
    job_id: str,
    db: DbSession,
    signal: str | None = Query(default=None),
) -> JobMapResponse:
    """获取意图地图两层簇卡结构与确定性导语（支持按不满信号筛选）。"""
    return get_job_map(db, job_id, signal=signal)


@router.get("/{job_id}/heatmap", response_model=JobHeatmapResponse)
def get_heatmap(job_id: str, db: DbSession) -> JobHeatmapResponse:
    """获取 6 类失败 × 意图大类矩阵分布。"""
    return get_job_heatmap(db, job_id)
