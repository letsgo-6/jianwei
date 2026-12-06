"""B6 机会列表、详情、决策（采纳/忽略）与 Markdown 导出接口。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.jobs.opportunities_service import decide_opportunity
from app.query.opportunities import (
    export_job_opportunities_md,
    export_opportunity_md,
    get_opportunity_detail,
    list_job_opportunities,
)
from app.schemas.opportunities import (
    OpportunityDecisionRequest,
    OpportunityDecisionResponse,
    OpportunityListResponse,
    OpportunityRead,
)

router = APIRouter(tags=["opportunities"])
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/jobs/{job_id}/opportunities", response_model=OpportunityListResponse)
def get_job_opportunities_list(
    job_id: str,
    db: DbSession,
    w1: float | None = Query(default=None, ge=0.0, le=2.0),
    w2: float | None = Query(default=None, ge=0.0, le=2.0),
    w3: float | None = Query(default=None, ge=0.0, le=2.0),
    w4: float | None = Query(default=None, ge=0.0, le=2.0),
    status: str | None = Query(default=None),
) -> OpportunityListResponse:
    """获取指定任务的机会候选排序与四维分项。"""
    return list_job_opportunities(db, job_id, w1=w1, w2=w2, w3=w3, w4=w4, status=status)


@router.get("/jobs/{job_id}/opportunities/export")
def export_job_opportunities(
    job_id: str,
    db: DbSession,
    w1: float | None = Query(default=None, ge=0.0, le=2.0),
    w2: float | None = Query(default=None, ge=0.0, le=2.0),
    w3: float | None = Query(default=None, ge=0.0, le=2.0),
    w4: float | None = Query(default=None, ge=0.0, le=2.0),
) -> PlainTextResponse:
    """导出当前任务下所有改进机会卡片（Markdown 文件流）。"""
    filename, md = export_job_opportunities_md(db, job_id, w1=w1, w2=w2, w3=w3, w4=w4)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityRead)
def get_opportunity(opportunity_id: str, db: DbSession) -> OpportunityRead:
    """获取单张机会卡片详情。"""
    return get_opportunity_detail(db, opportunity_id)


@router.get("/opportunities/{opportunity_id}/export")
def export_single_opportunity(opportunity_id: str, db: DbSession) -> PlainTextResponse:
    """导出单张机会卡片 Markdown（可直接粘贴飞书/Notion）。"""
    filename, md = export_opportunity_md(db, opportunity_id)
    return PlainTextResponse(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/opportunities/{opportunity_id}", response_model=OpportunityDecisionResponse)
def patch_opportunity_decision(
    opportunity_id: str,
    payload: OpportunityDecisionRequest,
    db: DbSession,
) -> OpportunityDecisionResponse:
    """采纳、忽略（必填原因）或恢复待定，并在服务端重算并持久化 rank。"""
    return decide_opportunity(db, opportunity_id, payload)
