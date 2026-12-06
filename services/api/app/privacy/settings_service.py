"""系统设置持久化服务（脱敏规则、模型映射、价目表、默认预算）。"""

from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.settings import AppSetting
from app.privacy.rules import default_redaction_rules, validate_custom_regex
from app.schemas.privacy import (
    AppSettingsPayload,
    ClusteringConfig,
    ModelPricing,
    ModelRoutingConfig,
    RedactionRuleConfig,
    ScoringSettings,
)

_REDACTION_RULES_KEY = "redaction_rules"
_MODEL_ROUTING_KEY = "model_routing"
_PRICING_KEY = "pricing"
_DEFAULT_BUDGET_KEY = "default_budget_cap"
_CLUSTERING_KEY = "clustering"
_SCORING_KEY = "scoring_profiles"


def _default_pricing() -> dict[str, ModelPricing]:
    return {
        "deepseek-chat": ModelPricing(in_per_1m=2.0, out_per_1m=8.0),
        "qwen-plus": ModelPricing(in_per_1m=4.0, out_per_1m=12.0),
        "mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0),
    }


def get_redaction_rules(db: Session) -> list[RedactionRuleConfig]:
    """读取持久化脱敏规则；尚未配置时返回 5 条默认规则。"""
    row = db.get(AppSetting, _REDACTION_RULES_KEY)
    if row is None or not isinstance(row.value, dict):
        return default_redaction_rules()

    raw_items = row.value.get("rules")
    if not isinstance(raw_items, list) or not raw_items:
        return default_redaction_rules()

    return [RedactionRuleConfig.model_validate(item) for item in raw_items]


def save_redaction_rules(
    db: Session,
    rules: list[RedactionRuleConfig],
) -> list[RedactionRuleConfig]:
    """校验并保存脱敏规则到 app_settings。"""
    for rule in rules:
        if not rule.name.strip():
            raise AppError("E_INVALID_RULE", "规则名称不能为空", status_code=400)
        if not rule.placeholder.strip():
            raise AppError(
                "E_INVALID_RULE",
                f"规则「{rule.name}」的占位符不能为空",
                status_code=400,
            )
        valid, _, _, err = validate_custom_regex(rule.regex)
        if not valid:
            raise AppError(
                "E_INVALID_REGEX",
                f"规则「{rule.name}」正则校验失败：{err}",
                status_code=400,
                details={"rule_id": rule.id},
            )

    _upsert_setting(db, _REDACTION_RULES_KEY, {"rules": [r.model_dump() for r in rules]})
    return rules


def _upsert_setting(db: Session, key: str, value: dict[str, Any]) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=value)
    else:
        row.value = value
    db.add(row)


def get_model_routing(db: Session) -> ModelRoutingConfig:
    """读取模型角色映射配置。"""
    row = db.get(AppSetting, _MODEL_ROUTING_KEY)
    if row is None or not isinstance(row.value, dict):
        return ModelRoutingConfig()
    return ModelRoutingConfig.model_validate(row.value)


def get_pricing(db: Session) -> dict[str, ModelPricing]:
    """读取模型单价表（每 1M tokens）。"""
    row = db.get(AppSetting, _PRICING_KEY)
    if row is None or not isinstance(row.value, dict) or not row.value:
        return _default_pricing()
    return {k: ModelPricing.model_validate(v) for k, v in row.value.items()}


def get_default_budget_cap(db: Session) -> float:
    """读取默认预算上限。"""
    row = db.get(AppSetting, _DEFAULT_BUDGET_KEY)
    if row is None or not isinstance(row.value, dict):
        return 60.0
    val = row.value.get("amount")
    return float(val) if isinstance(val, (int, float)) and val > 0 else 60.0


def get_clustering_config(db: Session) -> ClusteringConfig:
    """读取向量化与聚类参数配置。"""
    row = db.get(AppSetting, _CLUSTERING_KEY)
    if row is None or not isinstance(row.value, dict):
        return ClusteringConfig()
    return ClusteringConfig.model_validate(row.value)


def get_scoring_settings(db: Session) -> ScoringSettings:
    """读取团队机会分口径与二级大类价值权重。"""
    row = db.get(AppSetting, _SCORING_KEY)
    if row is None or not isinstance(row.value, dict):
        return ScoringSettings()
    return ScoringSettings.model_validate(row.value)


def get_app_settings(db: Session) -> AppSettingsPayload:
    """获取完整应用设置。"""
    return AppSettingsPayload(
        redaction_rules=get_redaction_rules(db),
        model_routing=get_model_routing(db),
        pricing=get_pricing(db),
        default_budget_cap=get_default_budget_cap(db),
        clustering=get_clustering_config(db),
        scoring=get_scoring_settings(db),
    )


def update_app_settings(db: Session, payload: AppSettingsPayload) -> AppSettingsPayload:
    """更新应用设置并返回最新值。"""
    if payload.redaction_rules:
        save_redaction_rules(db, payload.redaction_rules)
    elif db.get(AppSetting, _REDACTION_RULES_KEY) is None:
        save_redaction_rules(db, default_redaction_rules())

    _upsert_setting(db, _MODEL_ROUTING_KEY, payload.model_routing.model_dump())
    if payload.pricing:
        _upsert_setting(
            db,
            _PRICING_KEY,
            {k: v.model_dump() for k, v in payload.pricing.items()},
        )
    _upsert_setting(db, _DEFAULT_BUDGET_KEY, {"amount": payload.default_budget_cap})
    _upsert_setting(db, _CLUSTERING_KEY, payload.clustering.model_dump())
    _upsert_setting(db, _SCORING_KEY, payload.scoring.model_dump())
    db.commit()
    return get_app_settings(db)
