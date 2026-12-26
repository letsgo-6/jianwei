"""分析任务、打标结构化输出、成本预估与进度流的 Pydantic 契约。"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LabelOutput(BaseModel):
    """单条会话打标的结构化输出契约。"""

    task_summary: str = Field(min_length=1, description="用户核心诉求的一句话摘要")
    domain: str = Field(min_length=1, description="所属业务领域/一级场景")
    outcome: Literal["成功", "部分成功", "失败", "无法判断"]
    failure_types: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    evidence: str = Field(default="", description="必须逐字引自脱敏后原文的关键证据片段")
    confidence: float = Field(ge=0.0, le=1.0, default=0.8)


class EstimateBreakdownItem(BaseModel):
    """成本预估分项。"""

    stage: str
    label: str
    model: str
    estimated_cost: float


class JobEstimateRequest(BaseModel):
    """POST /api/jobs/estimate 成本与时长预估请求。"""

    dataset_id: str
    sample_mode: Literal["full", "random"] = "full"
    sample_size: int | None = Field(default=None, ge=1)
    prompt_version: str = "v0.5"
    budget_cap: float = Field(default=60.0, gt=0)
    provider: Literal["mock", "openai_compatible"] | None = None
    max_stage: Literal["redact", "label", "embed", "cluster", "name", "score", "evalgen"] = (
        "evalgen"
    )
    template: str = "full_report"


class JobEstimateResponse(BaseModel):
    """POST /api/jobs/estimate 预估结果（基于 20 条抽样实测平均 token）。"""

    dataset_id: str
    conversation_count: int
    avg_input_tokens: int
    avg_output_tokens: int
    cost: float
    duration_sec: int
    currency: str = "CNY"
    model: str
    prompt_version: str
    breakdown: list[EstimateBreakdownItem] = Field(default_factory=list)


class JobCreateRequest(BaseModel):
    """POST /api/jobs 创建分析任务请求。"""

    dataset_id: str
    name: str | None = None
    prompt_version: str = "v0.3"
    budget_cap: float = Field(default=60.0, gt=0)
    concurrency: int = Field(default=16, ge=1, le=64)
    template: str = "full_report"
    provider: Literal["mock", "openai_compatible"] | None = None
    max_stage: Literal["redact", "label", "embed", "cluster", "name", "score", "evalgen"] = (
        "evalgen"
    )


class JobCreateResponse(BaseModel):
    """POST /api/jobs 返回。"""

    job_id: str
    status: str


class JobStageRead(BaseModel):
    """单个流水线阶段进度。"""

    stage_key: str
    label: str
    status: str
    total: int
    done: int
    failed: int
    cost_spent: float
    attempts: int
    last_error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobLogEntry(BaseModel):
    """任务运行事件日志条目。"""

    ts: datetime
    level: str
    message: str


class JobSummary(BaseModel):
    """工作台任务列表条目。"""

    id: str
    dataset_id: str
    dataset_name: str
    name: str
    status: str
    stage_current: str | None = None
    is_demo: bool = False
    cost_estimated: float
    cost_spent: float
    budget_cap: float
    total_conversations: int = 0
    done_conversations: int = 0
    failed_conversations: int = 0
    failure_rate: float | None = None
    dsat_rate: float | None = None
    duration_sec: int | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobListResponse(BaseModel):
    """GET /api/jobs 列表响应。"""

    items: list[JobSummary]
    total: int


class JobDetailResponse(BaseModel):
    """GET /api/jobs/{job_id} 详情响应。"""

    id: str
    dataset_id: str
    dataset_name: str
    name: str
    status: str
    stage_current: str | None = None
    is_demo: bool = False
    cost_estimated: float
    cost_spent: float
    budget_cap: float
    eta_sec: int | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] | None = None
    stages: list[JobStageRead] = Field(default_factory=list)
    recent_logs: list[JobLogEntry] = Field(default_factory=list)
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobResumeRequest(BaseModel):
    """POST /api/jobs/{job_id}/resume 续跑请求（可同时调高预算上限）。"""

    budget_cap: float | None = Field(default=None, gt=0)


class JobActionResponse(BaseModel):
    """续跑或取消操作响应。"""

    job_id: str
    status: str
