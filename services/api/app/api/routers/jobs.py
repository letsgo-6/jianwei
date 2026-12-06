"""分析任务 REST 与 SSE 进度流路由（L4 只做参数解析与委托，不含 SQL 与业务逻辑）。"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.events import event_bus
from app.jobs.progress import job_channel
from app.jobs.service import (
    cancel_job,
    create_and_start_job,
    estimate_job,
    get_job_detail,
    list_all_jobs,
    resume_job,
)
from app.schemas.jobs import (
    JobActionResponse,
    JobCreateRequest,
    JobCreateResponse,
    JobDetailResponse,
    JobEstimateRequest,
    JobEstimateResponse,
    JobListResponse,
    JobResumeRequest,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("/estimate", response_model=JobEstimateResponse)
def estimate_job_endpoint(
    payload: JobEstimateRequest,
    db: Annotated[Session, Depends(get_db)],
) -> JobEstimateResponse:
    """抽样 20 条实测平均 token，返回成本与时长预估。"""
    return estimate_job(db, payload)


@router.post("", response_model=JobCreateResponse, status_code=201)
async def create_job_endpoint(
    payload: JobCreateRequest,
    db: Annotated[Session, Depends(get_db)],
) -> JobCreateResponse:
    """创建分析任务并入队执行。"""
    return await create_and_start_job(db, payload)


@router.get("", response_model=JobListResponse)
def list_jobs_endpoint(db: Annotated[Session, Depends(get_db)]) -> JobListResponse:
    """获取任务列表（工作台）。"""
    return list_all_jobs(db)


@router.get("/{job_id}", response_model=JobDetailResponse)
def get_job_detail_endpoint(
    job_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> JobDetailResponse:
    """获取单个任务详情与 7 阶段进度。"""
    return get_job_detail(db, job_id)


@router.post("/{job_id}/resume", response_model=JobActionResponse)
async def resume_job_endpoint(
    job_id: str,
    db: Annotated[Session, Depends(get_db)],
    payload: JobResumeRequest | None = None,
) -> JobActionResponse:
    """断点续跑（支持可选调高预算上限）。"""
    return await resume_job(db, job_id, budget_cap=payload.budget_cap if payload else None)


@router.post("/{job_id}/cancel", response_model=JobActionResponse)
def cancel_job_endpoint(
    job_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> JobActionResponse:
    """取消任务，已完成部分保留。"""
    return cancel_job(db, job_id)


def _format_sse(event_name: str, data: dict[str, object]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/{job_id}/events")
async def stream_job_events_endpoint(
    job_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    """SSE 四类事件流（stage / cost / log / done）。"""
    detail = get_job_detail(db, job_id)

    async def event_stream() -> AsyncIterator[str]:
        active_stage = next(
            (s for s in detail.stages if s.stage_key == (detail.stage_current or "label")),
            detail.stages[0] if detail.stages else None,
        )
        if active_stage is not None:
            yield _format_sse(
                "stage",
                {
                    "stage": active_stage.stage_key,
                    "status": active_stage.status,
                    "done": active_stage.done,
                    "total": active_stage.total,
                    "failed": active_stage.failed,
                    "eta_sec": detail.eta_sec,
                },
            )
        yield _format_sse(
            "cost",
            {
                "spent": round(detail.cost_spent, 4),
                "cap": round(detail.budget_cap, 2),
                "currency": "CNY",
            },
        )

        if detail.status in ("succeeded", "failed", "canceled", "paused_budget"):
            yield _format_sse("done", {"status": detail.status, "duration_sec": 0})
            return

        async with event_bus.subscribe(job_channel(job_id)) as queue:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                ev_name = str(msg.get("event") or "log")
                ev_data = msg.get("data") or {}
                yield _format_sse(ev_name, ev_data)
                if ev_name == "done":
                    break

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
