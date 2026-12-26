"""B7 评测集生成、工作台审核列表、状态更新与 JSONL/promptfoo 导出路由。"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.jobs.evalcases_actions import patch_eval_case, trigger_evalcases_generation
from app.query.evalcases import (
    export_job_evalcases_jsonl,
    export_job_promptfoo_yaml,
    list_eval_gate_reports,
    list_eval_runs,
    list_eval_sets,
    list_job_evalcases,
)
from app.schemas.evalcases import (
    EvalCaseGenerateRequest,
    EvalCaseGenerateResponse,
    EvalCaseListResponse,
    EvalCasePatchRequest,
    EvalCasePatchResponse,
    EvalGateReportListResponse,
    EvalRunListResponse,
    EvalSetListResponse,
)

router = APIRouter(tags=["evalcases"])
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/evalsets", response_model=EvalSetListResponse)
def get_eval_sets(db: DbSession) -> EvalSetListResponse:
    """获取全站任务的评测集资产摘要列表。"""
    return list_eval_sets(db)


@router.get("/evals/runs", response_model=EvalRunListResponse)
def get_eval_runs(db: DbSession) -> EvalRunListResponse:
    """获取打标 Prompt 校准历史档案（只读查询 eval_runs 表）。"""
    return list_eval_runs(db)


@router.get("/evals/reports", response_model=EvalGateReportListResponse)
def get_eval_reports() -> EvalGateReportListResponse:
    """安全枚举 data/exports/eval_*.json 汇总门禁报告（只读）。"""
    return list_eval_gate_reports()


@router.post("/jobs/{job_id}/evalcases/generate", response_model=EvalCaseGenerateResponse)
async def generate_job_evalcases(
    job_id: str,
    payload: EvalCaseGenerateRequest,
    db: DbSession,
) -> EvalCaseGenerateResponse:
    """从指定任务的失败簇或机会卡片生成去重后的评测用例草稿。"""
    return await trigger_evalcases_generation(db, job_id, payload)


@router.get("/jobs/{job_id}/evalcases", response_model=EvalCaseListResponse)
def get_job_evalcases(
    job_id: str,
    db: DbSession,
    status: str | None = Query(default=None),
    cluster_id: str | None = Query(default=None),
    include_duplicates: bool = Query(default=False),
) -> EvalCaseListResponse:
    """获取评测工作台用例队列与审核进度统计。"""
    return list_job_evalcases(
        db,
        job_id,
        status=status,
        cluster_id=cluster_id,
        include_duplicates=include_duplicates,
    )


@router.patch("/evalcases/{case_id}", response_model=EvalCasePatchResponse)
def update_evalcase(
    case_id: str,
    payload: EvalCasePatchRequest,
    db: DbSession,
) -> EvalCasePatchResponse:
    """更新单条评测用例（确认 / 编辑 Rubric / 驳回 / 撤销）。"""
    return patch_eval_case(db, case_id, payload)


@router.get("/jobs/{job_id}/evalcases/export")
def export_job_evalcases(
    job_id: str,
    db: DbSession,
    format: Literal["jsonl", "promptfoo"] = Query(default="jsonl"),
    status: Literal["confirmed", "all"] = Query(default="confirmed"),
) -> PlainTextResponse:
    """导出可被 promptfoo 直接加载的 JSONL 或示例 YAML 配置文件。"""
    if format == "promptfoo":
        filename, yaml_text = export_job_promptfoo_yaml(db, job_id, status=status)
        return PlainTextResponse(
            content=yaml_text,
            media_type="application/yaml; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    filename, jsonl_text = export_job_evalcases_jsonl(db, job_id, status=status)
    return PlainTextResponse(
        content=jsonl_text,
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
