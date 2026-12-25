"""隐私脱敏规则、实时预览与系统设置的 Pydantic 契约。"""

from typing import Literal

from pydantic import BaseModel, Field


class RedactionRuleConfig(BaseModel):
    """单条脱敏规则配置（内置规则或自定义正则）。"""

    id: str
    name: str
    regex: str
    placeholder: str
    enabled: bool = True
    order: int = 100
    builtin: bool = False
    warning: str | None = None


class RedactionRuleHit(BaseModel):
    """单条脱敏规则命中统计。"""

    rule_id: str
    name: str
    placeholder: str
    enabled: bool
    hit_count: int
    warning: str | None = None


class RedactionDiffMessage(BaseModel):
    """原文与脱敏后左右对照单条消息。"""

    source_id: str
    role: str
    turn: int
    original: str
    redacted: str
    matched_rules: list[str] = Field(default_factory=list)


class RedactionPreviewRequest(BaseModel):
    """POST /api/datasets/{dataset_id}/redaction/preview 请求体。"""

    rules: list[RedactionRuleConfig] | None = None
    sample_limit: int = Field(default=100, ge=1, le=500)
    preview_items: int = Field(default=5, ge=1, le=20)


class RedactionPreviewResponse(BaseModel):
    """脱敏预览响应（基于文件流实时计算，原文不落库）。"""

    dataset_id: str
    scanned_conversations: int
    total_hits: int
    items: list[RedactionDiffMessage]
    stats: list[RedactionRuleHit]


class CustomRegexValidateRequest(BaseModel):
    """POST /api/settings/redaction/validate 请求体。"""

    name: str
    regex: str
    placeholder: str
    dataset_id: str | None = None


class CustomRegexValidateResponse(BaseModel):
    """自定义正则编译与样本命中测试响应。"""

    valid: bool
    hit_count: int = 0
    sample_matches: list[str] = Field(default_factory=list)
    error: str | None = None


class ModelPricing(BaseModel):
    """模型单价（每 1M tokens，人民币元）。"""

    in_per_1m: float = Field(ge=0.0, default=2.0)
    out_per_1m: float = Field(ge=0.0, default=8.0)


class ModelRoutingConfig(BaseModel):
    """模型角色路由配置（不硬编码在业务代码里）。"""

    provider: Literal["mock", "openai_compatible"] = "mock"
    cheap: str = "deepseek-chat"
    strong: str = "qwen-plus"
    judge: str = "qwen-plus"
    base_url: str = ""
    requests_per_minute: int = Field(default=1200, ge=10, le=60000)


class ClusteringConfig(BaseModel):
    """B4 向量化、降维、HDBSCAN 聚类与批量命名参数配置（写入 jobs.config 保证可复现）。"""

    embedding_provider: Literal["auto", "bge-m3", "local_fast"] = "auto"
    embedding_model: str = "BAAI/bge-m3"
    batch_size: int = Field(default=32, ge=4, le=256)
    random_state: int = Field(default=42, ge=0)
    umap_threshold: int = Field(default=3000, ge=100)
    umap_n_components: int = Field(default=5, ge=2, le=32)
    min_cluster_size_ratio: float = Field(default=0.005, gt=0.0, le=0.2)
    min_cluster_size_floor: int = Field(default=10, ge=2, le=200)
    min_samples: int = Field(default=5, ge=1, le=50)
    tail_share_threshold: float = Field(default=0.005, ge=0.0, le=0.1)
    max_named_clusters: int = Field(default=60, ge=8, le=200)


class ScoringProfile(BaseModel):
    """机会分四维指数团队口径。"""

    name: str = Field(min_length=1, max_length=32)
    w1: float = Field(default=1.0, ge=0.0, le=2.0)
    w2: float = Field(default=1.0, ge=0.0, le=2.0)
    w3: float = Field(default=1.0, ge=0.0, le=2.0)
    w4: float = Field(default=1.0, ge=0.0, le=2.0)


def _default_scoring_profiles() -> list[ScoringProfile]:
    return [
        ScoringProfile(name="均衡", w1=1.0, w2=1.0, w3=1.0, w4=1.0),
        ScoringProfile(name="重失败", w1=0.8, w2=1.5, w3=1.0, w4=1.0),
        ScoringProfile(name="重不满", w1=0.8, w2=1.0, w3=1.0, w4=1.6),
        ScoringProfile(name="重价值", w1=0.8, w2=1.0, w3=1.6, w4=1.0),
    ]


class ScoringSettings(BaseModel):
    """B6 机会排序团队口径与二级大类业务价值权重（1-5）。"""

    active_profile: str = "均衡"
    profiles: list[ScoringProfile] = Field(default_factory=_default_scoring_profiles)
    category_value_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "售后退款": 4.0,
            "订单物流": 3.5,
            "发票税务": 3.0,
            "账户安全": 4.0,
            "技术研发": 3.5,
            "优惠活动": 2.5,
            "产品咨询": 3.0,
        }
    )


class AppSettingsPayload(BaseModel):
    """GET/PUT /api/settings 契约载荷。"""

    redaction_rules: list[RedactionRuleConfig] = Field(default_factory=list)
    model_routing: ModelRoutingConfig = Field(default_factory=ModelRoutingConfig)
    pricing: dict[str, ModelPricing] = Field(
        default_factory=lambda: {
            "deepseek-chat": ModelPricing(in_per_1m=2.0, out_per_1m=8.0),
            "qwen-plus": ModelPricing(in_per_1m=4.0, out_per_1m=12.0),
            "mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0),
        }
    )
    default_budget_cap: float = Field(default=60.0, gt=0)
    clustering: ClusteringConfig = Field(default_factory=ClusteringConfig)
    scoring: ScoringSettings = Field(default_factory=ScoringSettings)


class LLMEnvStatusResponse(BaseModel):
    """GET/PUT/DELETE /api/settings/env 脱敏状态响应（绝不返回明文密钥）。"""

    has_api_key: bool = False
    api_key_masked: str = ""
    llm_base_url: str = ""
    env_file: str = ".env"


class LLMEnvUpdateRequest(BaseModel):
    """PUT /api/settings/env 可视化更新本地 .env 请求体。"""

    api_key: str | None = None
    clear_api_key: bool = False
    llm_base_url: str | None = None


class LLMModelProbeResult(BaseModel):
    """单个去重模型的连通性探测结果。"""

    role_labels: list[str] = Field(default_factory=list)
    model: str
    ok: bool
    latency_ms: int = 0
    reply_preview: str = ""
    error: str | None = None


class LLMConnectionTestRequest(BaseModel):
    """POST /api/settings/llm/test 连通性测试请求体（支持直接测草稿参数）。"""

    provider: Literal["mock", "openai_compatible"] = "openai_compatible"
    base_url: str = ""
    api_key: str | None = None
    cheap: str = "deepseek-chat"
    strong: str = "qwen-plus"
    judge: str = "qwen-plus"


class LLMConnectionTestResponse(BaseModel):
    """POST /api/settings/llm/test 连通性测试汇总响应。"""

    ok: bool
    provider: Literal["mock", "openai_compatible"]
    resolved_base_url: str = ""
    used_saved_key: bool = False
    latency_ms: int = 0
    results: list[LLMModelProbeResult] = Field(default_factory=list)
    message: str = ""
