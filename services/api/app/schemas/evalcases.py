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


class EvalRunRead(BaseModel):
    """单次 Prompt / 模型打标校准评测档案（映射 eval_runs 表）。"""

    id: str
    label_prompt_version: str
    model: str
    dataset_hash: str
    domain_accuracy: float
    domain_f1: dict[str, float] = Field(default_factory=dict)
    kappa: float
    failure_recall: dict[str, float] = Field(default_factory=dict)
    evidence_valid_rate: float
    sample_size: int
    created_at: datetime


class EvalRunListResponse(BaseModel):
    """GET /api/evals/runs 响应。"""

    items: list[EvalRunRead] = Field(default_factory=list)


class EvalBucketMetric(BaseModel):
    """按维度统计的通过率分桶。"""

    passed: int = 0
    total: int = 0
    rate: float = 0.0


class EvalGateItem(BaseModel):
    """单条发版门禁核验结果。"""

    gate: str
    actual: str
    ok: bool


class EvalBadcaseClause(BaseModel):
    """Badcase 中未满足的判定条款。"""

    clause: str
    kind: str = "must"
    satisfied: bool = False
    note: str = ""


class EvalBadcaseItem(BaseModel):
    """门禁评测中失败的用例归因摘要。"""

    id: str
    failure_type: str = ""
    domain: str = ""
    cluster: str = ""
    reason: str = ""
    failed_clauses: list[EvalBadcaseClause] = Field(default_factory=list)


class EvalModelReportSummary(BaseModel):
    """单个参评模型在某份门禁报告中的汇总指标。"""

    model: str
    overall: EvalBucketMetric = Field(default_factory=EvalBucketMetric)
    by_failure_type: dict[str, EvalBucketMetric] = Field(default_factory=dict)
    by_domain: dict[str, EvalBucketMetric] = Field(default_factory=dict)
    latency_ms: dict[str, float] = Field(default_factory=dict)
    candidate_usage: dict[str, float] = Field(default_factory=dict)
    judge_usage: dict[str, float] = Field(default_factory=dict)
    gates: list[EvalGateItem] = Field(default_factory=list)
    badcases: list[EvalBadcaseItem] = Field(default_factory=list)
    wall_time_sec: float | None = None
    all_gates_passed: bool = False


class EvalGateReportRead(BaseModel):
    """安全枚举 data/exports/eval_*.json 得到的门禁报告汇总。"""

    filename: str
    updated_at: datetime
    evalset_name: str
    evalset: str = ""
    sample_size: int = 0
    judge_model: str = ""
    system_prompt_file: str | None = None
    system_prompt_hash: str | None = None
    models: list[EvalModelReportSummary] = Field(default_factory=list)


class EvalGateReportListResponse(BaseModel):
    """GET /api/evals/reports 响应。"""

    items: list[EvalGateReportRead] = Field(default_factory=list)
