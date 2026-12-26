"""B6 机会分排序、需求卡片生成、决策与 Markdown 导出 Pydantic 契约。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class OpportunityCardDraftItem(BaseModel):
    """LLM 生成的单张机会卡草稿内容。"""

    cluster_id: str
    title: str = Field(min_length=2, max_length=80)
    problem: str = Field(min_length=4, max_length=400)
    suggestions: list[str] = Field(min_length=1, max_length=3)


class BatchOpportunityCardOutput(BaseModel):
    """批量机会卡生成结构化输出。"""

    cards: list[OpportunityCardDraftItem]


class OpportunityComponents(BaseModel):
    """四维机会分计算分项（前端拖动权重滑块时用它做零请求重排）。"""

    share: float
    failure_rate: float
    value_weight: float
    dsat_coeff: float


class OpportunityEvidenceRef(BaseModel):
    """机会卡片内嵌的原文证据入口（点击直达 /conversations/{id}）。"""

    conversation_id: str
    source_id: str
    task_summary: str
    outcome: str
    evidence: str = ""


class OpportunityRead(BaseModel):
    """机会卡片详情与列表条目。"""

    id: str
    job_id: str
    cluster_id: str
    cluster_label: str
    parent_label: str | None = None
    size: int = 0
    title: str
    problem: str
    suggestions: list[str] = Field(default_factory=list)
    evidence_conversations: list[OpportunityEvidenceRef] = Field(default_factory=list)
    components: OpportunityComponents
    score: float
    rank: int
    status: Literal["pending", "adopted", "ignored"] = "pending"
    ignore_reason: str | None = None
    card_md: str = ""
    cluster_adjusted: bool = False
    cluster_adjust_note: str | None = None
    created_at: datetime
    decided_at: datetime | None = None


class OpportunityWeightsPayload(BaseModel):
    """当前生效的四维指数权重。"""

    w1: float = 1.0
    w2: float = 1.0
    w3: float = 1.0
    w4: float = 1.0


class OpportunityListResponse(BaseModel):
    """GET /api/jobs/{job_id}/opportunities 响应（含北极星采纳统计与公式元数据）。"""

    job_id: str
    formula: str = "share^w1 × failure_rate^w2 × value_weight^w3 × dsat_coeff^w4"
    weights: OpportunityWeightsPayload = Field(default_factory=OpportunityWeightsPayload)
    active_profile: str = "均衡"
    items: list[OpportunityRead] = Field(default_factory=list)
    total: int = 0
    adopted_count: int = 0
    ignored_count: int = 0
    pending_count: int = 0
    north_star_adoption_rate: float = 0.0
    unclassified_failed_count: int = 0
    unclassified_cluster_count: int = 0
    excluded_filtered_count: int = 0


class OpportunityDecisionRequest(BaseModel):
    """PATCH /api/opportunities/{opportunity_id} 采纳 / 忽略 / 恢复待定请求。"""

    status: Literal["pending", "adopted", "ignored"]
    ignore_reason: str | None = None


class OpportunityDecisionResponse(BaseModel):
    """决策后返回的最新卡片状态与全列表汇总。"""

    opportunity: OpportunityRead
    adopted_count: int
    ignored_count: int
    pending_count: int
    north_star_adoption_rate: float
