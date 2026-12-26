"""数据集导入、字段映射、预览与采样的 Pydantic 请求/响应契约。"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.privacy import RedactionRuleConfig, RedactionRuleHit


class MappingConfig(BaseModel):
    """字段映射配置，支持 nested（嵌套消息数组）与 tabular（扁平多行聚合）两种模式。"""

    mode: Literal["nested", "tabular"]
    messages_field: str | None = None
    conversation_id_field: str | None = None
    role_field: str = "role"
    content_field: str = "content"
    timestamp_field: str | None = None
    turn_field: str | None = None
    role_aliases: dict[str, str] = Field(default_factory=dict)


class ParseErrorSample(BaseModel):
    """坏行错误样本摘要（最多保留前 5 条展示给用户）。"""

    line: int
    reason: Literal["invalid_json", "missing_content", "empty_conversation"]
    snippet: str


class PreviewMessage(BaseModel):
    """预览用标准化消息。"""

    role: str
    content: str
    turn: int
    timestamp: str | None = None


class PreviewConversation(BaseModel):
    """预览用完整会话（保留角色、轮次、换行与代码块）。"""

    source_id: str
    started_at: str | None = None
    turn_count: int
    char_len: int
    messages: list[PreviewMessage]


class DatasetUploadResponse(BaseModel):
    """POST /api/datasets 上传探测响应。"""

    dataset_id: str
    name: str
    source_format: Literal["json", "jsonl", "csv"]
    file_size: int
    detected_format: str
    confidence: float
    requires_manual: bool
    detected_schema: dict[str, Any]


class MappingSuggestResponse(BaseModel):
    """GET /api/datasets/{dataset_id}/mapping/suggest 映射建议响应。"""

    dataset_id: str
    detected_format: str
    confidence: float
    requires_manual: bool
    available_fields: list[str]
    mapping: MappingConfig
    samples: list[dict[str, Any]]


class MappingConfirmRequest(BaseModel):
    """POST /api/datasets/{dataset_id}/mapping 确认或手改映射请求。"""

    mapping: MappingConfig


class MappingConfirmResponse(BaseModel):
    """POST /api/datasets/{dataset_id}/mapping 确认后的渲染预览与坏行统计。"""

    dataset_id: str
    mapping: MappingConfig
    row_total: int
    valid_conversations: int
    row_skipped: int
    skip_reasons: dict[str, int]
    time_range: tuple[str, str] | None = None
    preview: list[PreviewConversation]
    parse_errors: list[ParseErrorSample]


class DatasetCommitRequest(BaseModel):
    """POST /api/datasets/{dataset_id}/commit 确认采样并入库请求。"""

    sample_mode: Literal["full", "random"] = "full"
    sample_size: int | None = Field(default=None, ge=1)
    redaction_rules: list[RedactionRuleConfig] | None = None


class DatasetCommitResponse(BaseModel):
    """POST /api/datasets/{dataset_id}/commit 入库结果响应。"""

    dataset_id: str
    row_total: int
    committed_conversations: int
    committed_messages: int
    row_skipped: int
    skip_reasons: dict[str, int]
    sample_mode: Literal["full", "random"]
    sample_size: int | None = None
    total_redactions: int = 0
    redaction_stats: list[RedactionRuleHit] = Field(default_factory=list)


class DatasetSummary(BaseModel):
    """数据集列表项摘要。"""

    id: str
    name: str
    source_format: str
    file_size: int
    row_total: int
    committed_conversations: int = 0
    row_skipped: int
    skip_reasons: dict[str, int]
    sample_mode: str
    sample_size: int | None = None
    created_at: datetime


class DatasetListResponse(BaseModel):
    """GET /api/datasets 列表响应。"""

    items: list[DatasetSummary]
    total: int
