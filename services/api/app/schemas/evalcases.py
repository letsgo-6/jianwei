"""B7 回归评测用例生成、簇内去重、人工审核与 JSONL/promptfoo 导出契约。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class EvalRubricPayload(BaseModel):
    """评测判定标准（禁止标准答案，拆分为必须做到与不得做到）。"""

    must: list[str] = Field(min_length=1, max_length=5)
    must_not: list[str] = Field(default_factory=list, max_length=5)


class BatchEvalRubricItem(BaseModel):
    """LLM 批量生成单条用例 Rubric 输出。"""

    case_key: str
    must: list[str] = Field(min_length=1, max_length=3)
    must_not: list[str] = Field(min_length=1, max_length=2)


class BatchEvalRubricOutput(BaseModel):
    """LLM 批量生成 Rubric 包装结构。"""

    rubrics: list[BatchEvalRubricItem]


class EvalCaseContextItem(BaseModel):
    """评测用例前置上下文（严禁包含助手轮，仅保留证据轮之前最多 3 轮用户发言）。"""

    role: Literal["user"] = "user"
    content: str
    turn: int


class EvalCaseDuplicateRef(BaseModel):
    """簇内余弦 > 0.9 去重后被折叠的相似用例引用。"""

    id: str
    source_conversation_id: str
    source_id: str
    input: str


class EvalCaseRead(BaseModel):
    """评测集工作台列表/详情条目。"""

    id: str
    job_id: str
    source_conversation_id: str
    source_id: str
    cluster_id: str | None = None
    cluster_label: str = "未归类"
    failure_type: str
    input: str
    context: list[EvalCaseContextItem] = Field(default_factory=list)
    rubric: EvalRubricPayload
    status: Literal["draft", "confirmed", "rejected"] = "draft"
    edited: bool = False
    reject_reason: str | None = None
    review_ms: int | None = None
    dedup_group: str | None = None
    duplicate_count: int = 0
    duplicates: list[EvalCaseDuplicateRef] = Field(default_factory=list)
    created_at: datetime


class EvalCaseStats(BaseModel):
    """评测审核统计与人工确认通过率。"""

    total_primary: int = 0
    draft_count: int = 0
    confirmed_count: int = 0
    rejected_count: int = 0
    dedup_folded_count: int = 0
    reviewed_count: int = 0
    approval_rate: float = 0.0
    avg_review_ms: int | None = None


class EvalCaseListResponse(BaseModel):
    """GET /api/jobs/{job_id}/evalcases 响应。"""

    job_id: str
    items: list[EvalCaseRead] = Field(default_factory=list)
    stats: EvalCaseStats = Field(default_factory=EvalCaseStats)


class EvalCaseGenerateRequest(BaseModel):
    """POST /api/jobs/{job_id}/evalcases/generate 请求体。"""

    cluster_ids: list[str] | None = None
    opportunity_id: str | None = None
    max_cases: int = Field(default=50, ge=1, le=200)


class EvalCaseGenerateResponse(BaseModel):
    """评测用例生成结果。"""

    job_id: str
    job_stage_id: str
    created_count: int = 0
    skipped_existing_count: int = 0
    dedup_folded_count: int = 0
    total_primary: int = 0


class EvalCasePatchRequest(BaseModel):
    """PATCH /api/evalcases/{case_id} 审核确认 / 编辑 / 驳回请求。"""

    status: Literal["draft", "confirmed", "rejected"] | None = None
    rubric: EvalRubricPayload | None = None
    reject_reason: str | None = None
    review_ms: int | None = Field(default=None, ge=0)
    edited: bool | None = None


class EvalCasePatchResponse(BaseModel):
    """单条审核更新后响应。"""

    case: EvalCaseRead
    stats: EvalCaseStats


class EvalSetSummary(BaseModel):
    """全局 /evals 资产页按任务聚合的评测集概要。"""

    job_id: str
    job_name: str
    dataset_name: str
    status: str
    total_primary: int = 0
    confirmed_count: int = 0
    draft_count: int = 0
    rejected_count: int = 0
    dedup_folded_count: int = 0
    approval_rate: float = 0.0
    avg_review_ms: int | None = None
    created_at: datetime


class EvalSetListResponse(BaseModel):
    """GET /api/evalsets 响应。"""

    items: list[EvalSetSummary] = Field(default_factory=list)
