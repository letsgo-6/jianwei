"""B5 洞察看板、意图地图、失败分布热力图与单条会话证据下钻 Pydantic 契约。"""

from datetime import datetime

from pydantic import BaseModel, Field

FAILURE_TYPE_ORDER: tuple[str, ...] = (
    "F-HAL",
    "F-OFF",
    "F-INT",
    "F-KNO",
    "F-TOOL",
    "F-REF",
)

FAILURE_TYPE_LABELS: dict[str, str] = {
    "F-HAL": "模型幻觉",
    "F-OFF": "答非所问/敷衍",
    "F-INT": "意图误判",
    "F-KNO": "知识缺失",
    "F-TOOL": "工具调用失败",
    "F-REF": "拒答/无权",
}


class OverviewTotals(BaseModel):
    """报告规模总览。"""

    conversations: int
    effective_conversations: int
    labeled: int
    failed_tasks: int
    l2_count: int
    l1_count: int


class OverviewKpis(BaseModel):
    """看板顶部四大 KPI（严格对齐 analysis/scoring 口径）。"""

    total_conversations: int
    success_rate: float
    partial_rate: float
    failure_rate: float
    unknown_rate: float
    dsat_rate: float


class SignalClusterRef(BaseModel):
    """信号在各一级簇上的分布摘要。"""

    cluster_id: str
    cluster_label: str
    count: int


class OverviewSignalItem(BaseModel):
    """单个不满信号条统计。"""

    signal: str
    count: int
    share_of_total: float
    share_of_dsat: float
    top_clusters: list[SignalClusterRef] = Field(default_factory=list)


class OverviewRedactionRule(BaseModel):
    """单条脱敏规则命中统计。"""

    rule_id: str
    name: str
    placeholder: str
    hit_count: int


class OverviewRedactions(BaseModel):
    """底部数据处理（脱敏说明）条数据。"""

    total_hits: int
    rules: list[OverviewRedactionRule] = Field(default_factory=list)


class OverviewDataQuality(BaseModel):
    """数据质量与可信度元数据。"""

    row_total: int
    row_skipped: int
    skip_reasons: dict[str, int] = Field(default_factory=dict)
    invalid_label_count: int
    evidence_valid_rate: float


class JobHeatmapResponse(BaseModel):
    """GET /api/jobs/{job_id}/heatmap 响应（N 个二级大类 × 6 类失败）。"""

    job_id: str
    x: list[str] = Field(default_factory=list)
    x_cluster_ids: list[str] = Field(default_factory=list)
    x_sizes: list[int] = Field(default_factory=list)
    y_codes: list[str] = Field(default_factory=list)
    y_labels: list[str] = Field(default_factory=list)
    matrix: list[list[int]] = Field(default_factory=list)
    x_totals: list[int] = Field(default_factory=list)
    y_totals: list[int] = Field(default_factory=list)
    total_failures: int = 0


class MapClusterCard(BaseModel):
    """/map 卡片网格中的单个一级簇（含最多 3 条代表原话摘要）。"""

    id: str
    parent_id: str | None = None
    label: str
    description: str = ""
    size: int = 0
    effective_size: int = 0
    share: float = 0.0
    failure_rate: float = 0.0
    dsat_rate: float = 0.0
    signal_breakdown: dict[str, int] = Field(default_factory=dict)
    failure_breakdown: dict[str, int] = Field(default_factory=dict)
    sample_summaries: list[str] = Field(default_factory=list)
    is_other: bool = False
    is_outlier: bool = False


class MapLevel2Group(BaseModel):
    """/map 二级大类及下属一级簇。"""

    id: str
    label: str
    description: str = ""
    size: int = 0
    effective_size: int = 0
    share: float = 0.0
    failure_rate: float = 0.0
    dsat_rate: float = 0.0
    children: list[MapClusterCard] = Field(default_factory=list)


class JobMapResponse(BaseModel):
    """GET /api/jobs/{job_id}/map 响应（含确定性模板生成的一句话导语）。"""

    job_id: str
    headline: str
    total_conversations: int
    total_effective_conversations: int
    active_signal: str | None = None
    level2: list[MapLevel2Group] = Field(default_factory=list)
    other_clusters: list[MapClusterCard] = Field(default_factory=list)
    other_size: int = 0
    other_share: float = 0.0
    other_failure_rate: float = 0.0


class JobOverviewResponse(BaseModel):
    """GET /api/jobs/{job_id}/overview 首屏聚合响应（首屏仅发此一次请求）。"""

    job_id: str
    job_name: str
    dataset_name: str
    finished_at: datetime | None = None
    totals: OverviewTotals
    kpis: OverviewKpis
    signals: list[OverviewSignalItem] = Field(default_factory=list)
    redactions: OverviewRedactions
    data_quality: OverviewDataQuality
    map: JobMapResponse
    heatmap: JobHeatmapResponse


class ConversationMessageRead(BaseModel):
    """单轮脱敏消息。"""

    id: str
    role: str
    content: str
    turn: int
    created_at: datetime


class ConversationLabelRead(BaseModel):
    """该会话在指定 job 下的打标结论与精确证据偏移。"""

    task_summary: str
    domain: str
    outcome: str
    failure_types: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    evidence: str = ""
    evidence_message_id: str | None = None
    evidence_start: int | None = None
    evidence_end: int | None = None
    evidence_valid: bool = False
    confidence: float = 0.0
    prompt_version: str = ""


class ConversationClusterRef(BaseModel):
    """该会话所属有效簇信息（叠加 overrides 后）。"""

    cluster_id: str
    label: str
    parent_id: str | None = None
    parent_label: str | None = None
    size: int = 0
    share: float = 0.0
    failure_rate: float = 0.0


class ConversationDetailResponse(BaseModel):
    """GET /api/conversations/{conversation_id} 响应（两层/两次点击直达原文）。"""

    conversation_id: str
    dataset_id: str
    source_id: str
    job_id: str | None = None
    started_at: datetime | None = None
    turn_count: int
    truncated: bool
    messages: list[ConversationMessageRead] = Field(default_factory=list)
    label: ConversationLabelRead | None = None
    cluster: ConversationClusterRef | None = None
    redactions: list[OverviewRedactionRule] = Field(default_factory=list)
    prev_conversation_id: str | None = None
    next_conversation_id: str | None = None


class ConversationSearchItem(BaseModel):
    """全局命令面板会话检索条目。"""

    conversation_id: str
    source_id: str
    job_id: str | None = None
    task_summary: str = ""
    outcome: str | None = None


class ConversationSearchResponse(BaseModel):
    """GET /api/conversations/search 响应。"""

    items: list[ConversationSearchItem] = Field(default_factory=list)
