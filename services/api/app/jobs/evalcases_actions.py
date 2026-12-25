"""B7 评测用例人工审核动作与异步生成委托注册入口（不含 analysis/llm 依赖，满足 L4 边界）。"""

from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.jobs.guards import ensure_job_writable
from app.models.eval import EvalCase
from app.models.job import Job
from app.query.evalcases import build_single_eval_case_read, compute_eval_case_stats
from app.schemas.evalcases import (
    EvalCaseGenerateRequest,
    EvalCaseGenerateResponse,
    EvalCasePatchRequest,
    EvalCasePatchResponse,
)

EvalgenExecutor = Callable[
    [Session, str, EvalCaseGenerateRequest],
    Awaitable[EvalCaseGenerateResponse],
]
_evalgen_executor: EvalgenExecutor | None = None


def register_evalgen_executor(executor: EvalgenExecutor) -> None:
    """由 JobRunner / 应用入口在初始化阶段注入评测用例生成执行器。"""
    global _evalgen_executor
    _evalgen_executor = executor


async def trigger_evalcases_generation(
    db: Session,
    job_id: str,
    payload: EvalCaseGenerateRequest,
) -> EvalCaseGenerateResponse:
    """委托已注册的流水线执行器生成评测用例。"""
    ensure_job_writable(db.get(Job, job_id))
    if _evalgen_executor is None:
        raise AppError(
            code="E_EVALGEN_UNAVAILABLE",
            message="评测集生成服务尚未初始化",
            status_code=503,
        )
    return await _evalgen_executor(db, job_id, payload)


def patch_eval_case(
    db: Session,
    case_id: str,
    payload: EvalCasePatchRequest,
    *,
    allow_demo: bool = False,
) -> EvalCasePatchResponse:
    """人工确认 / 编辑 Rubric / 驳回（强校验原因） / 撤销为待审。"""
    row = db.get(EvalCase, case_id)
    if row is None:
        raise AppError(
            code="E_EVALCASE_NOT_FOUND",
            message=f"没有找到评测用例：{case_id}",
            status_code=404,
            details={"evalcase_id": case_id},
        )
    ensure_job_writable(db.get(Job, row.job_id), allow_demo=allow_demo)

    if payload.status == "rejected":
        reason = (payload.reject_reason or "").strip()
        if not reason:
            raise AppError(
                code="E_REJECT_REASON_REQUIRED",
                message="驳回评测用例必须选择或填写具体原因",
                status_code=400,
                details={"evalcase_id": case_id},
            )
        row.reject_reason = reason
        row.status = "rejected"
    elif payload.status in ("draft", "confirmed"):
        row.status = payload.status
        row.reject_reason = None

    if payload.rubric is not None:
        must_clean = [s.strip() for s in payload.rubric.must if s.strip()][:5]
        must_not_clean = [s.strip() for s in payload.rubric.must_not if s.strip()][:5]
        if not must_clean:
            raise AppError(
                code="E_EVAL_RUBRIC_EMPTY",
                message="必须做到（must）条款不能为空",
                status_code=400,
                details={"evalcase_id": case_id},
            )
        row.rubric = {"must": must_clean, "must_not": must_not_clean}
        row.edited = True if payload.edited is None else payload.edited
    elif payload.edited is not None:
        row.edited = payload.edited

    if payload.review_ms is not None:
        row.review_ms = payload.review_ms

    db.add(row)
    db.commit()
    db.refresh(row)

    all_rows = list(db.scalars(select(EvalCase).where(EvalCase.job_id == row.job_id)).all())
    stats = compute_eval_case_stats(all_rows)
    case_read = build_single_eval_case_read(db, row)
    return EvalCasePatchResponse(case=case_read, stats=stats)
