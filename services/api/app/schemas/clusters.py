"""B4 聚类、批量命名、二级聚合、有效簇树与人工叠加修正的 Pydantic 契约。"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ClusterNameItem(BaseModel):
    """单个 L1 簇的命名结果。"""

    cluster_id: str
    name: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=300)


class BatchClusterNameOutput(BaseModel):
    """每批 8 簇 × 5 代表摘要的批量命名结构化输出。"""

    items: list[ClusterNameItem]


class Level2GroupItem(BaseModel):
    """单个二级聚合大类输出。"""

    name: str = Field(min_length=1, max_length=64)
    rationale: str = Field(min_length=1, max_length=400)
    child_cluster_ids: list[str] = Field(min_length=1)


class Level2GroupingOutput(BaseModel):
    """L1 -> L2 二级大类聚合结构化输出。"""

    groups: list[Level2GroupItem]


class ClusterNodeRead(BaseModel):
    """有效簇树中的单个节点（L1 或 L2）。"""

    id: str
    level: int
    parent_id: str | None = None
    label: str
    description: str = ""
    size: int = 0
    effective_size: int = 0
    share: float = 0.0
    success_rate: float = 0.0
    partial_rate: float = 0.0
    failure_rate: float = 0.0
    unknown_rate: float = 0.0
    dsat_rate: float = 0.0
    dsat_coeff: float = 1.0
    signal_breakdown: dict[str, int] = Field(default_factory=dict)
    failure_breakdown: dict[str, int] = Field(default_factory=dict)
    sample_conversation_ids: list[str] = Field(default_factory=list)
    value_weight: float = 3.0
    is_other: bool = False
    is_outlier: bool = False
    excluded: bool = False
    children: list["ClusterNodeRead"] = Field(default_factory=list)


class OtherBucketRead(BaseModel):
    """视图层折叠的「其他」虚拟簇（保留全部底层小簇以便展开）。"""

    id: str = "__other__"
    label: str = "其他"
    size: int = 0
    effective_size: int = 0
    share: float = 0.0
    failure_rate: float = 0.0
    dsat_rate: float = 0.0
    children: list[ClusterNodeRead] = Field(default_factory=list)


class ClusterOverrideRead(BaseModel):
    """已应用的人工叠加修正记录。"""

    id: str
    kind: Literal["rename", "merge", "move", "exclude"]
    source_cluster_id: str | None = None
    target_cluster_id: str | None = None
    conversation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None
    created_at: datetime


class ClusterOverrideCreateRequest(BaseModel):
    """POST /api/jobs/{job_id}/clusters/overrides 请求体。"""

    kind: Literal["rename", "merge", "move", "exclude"]
    source_cluster_id: str | None = None
    target_cluster_id: str | None = None
    conversation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None


class EffectiveClusterTreeResponse(BaseModel):
    """GET /api/jobs/{job_id}/clusters 统一有效簇树响应（overlay 后统计）。"""

    job_id: str
    total_conversations: int
    total_effective_conversations: int
    l2_count: int
    l1_count: int
    excluded_cluster_ids: list[str] = Field(default_factory=list)
    level2: list[ClusterNodeRead] = Field(default_factory=list)
    other_bucket: OtherBucketRead = Field(default_factory=OtherBucketRead)
    overrides: list[ClusterOverrideRead] = Field(default_factory=list)


class ClusterSampleConversation(BaseModel):
    """簇代表样本摘要。"""

    conversation_id: str
    task_summary: str
    outcome: str
    failure_types: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    evidence: str = ""
    membership_prob: float = 1.0


class ClusterDetailResponse(BaseModel):
    """GET /api/jobs/{job_id}/clusters/{cluster_id} 簇详情响应。"""

    job_id: str
    cluster: ClusterNodeRead
    parent_label: str | None = None
    samples: list[ClusterSampleConversation] = Field(default_factory=list)
    children_clusters: list[ClusterNodeRead] = Field(default_factory=list)


class ClusterConversationItem(BaseModel):
    """簇内会话分页列表项。"""

    conversation_id: str
    source_id: str
    turn_count: int
    task_summary: str
    domain: str
    outcome: str
    failure_types: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    evidence: str = ""
    confidence: float = 0.0
    membership_prob: float = 1.0
    is_outlier: bool = False


class ClusterConversationListResponse(BaseModel):
    """GET /api/jobs/{job_id}/clusters/{cluster_id}/conversations 分页响应。"""

    job_id: str
    cluster_id: str
    items: list[ClusterConversationItem] = Field(default_factory=list)
    total: int
    page: int
    size: int


class ClusterStabilityResponse(BaseModel):
    """同参数重跑或跨任务聚类稳定性 ARI 指标。"""

    job_id: str
    compare_job_id: str
    ari: float
    shared_conversations: int
