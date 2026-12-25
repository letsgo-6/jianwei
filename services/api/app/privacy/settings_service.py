"""系统设置持久化服务（脱敏规则、模型映射、价目表、默认预算与本地 .env 密钥）。"""

import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import _DEFAULT_ROOT, get_settings
from app.core.errors import AppError
from app.models.settings import AppSetting
from app.privacy.rules import default_redaction_rules, validate_custom_regex
from app.schemas.privacy import (
    AppSettingsPayload,
    ClusteringConfig,
    LLMConnectionTestRequest,
    LLMConnectionTestResponse,
    LLMEnvStatusResponse,
    LLMEnvUpdateRequest,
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


def _resolve_env_file() -> Path:
    """解析目标 .env 文件路径；允许测试通过 JIANWEI_ENV_FILE 隔离。"""
    override = os.environ.get("JIANWEI_ENV_FILE")
    if override:
        return Path(override)
    return _DEFAULT_ROOT / ".env"


def _mask_api_key(raw: str) -> str:
    """对 API Key 生成不可逆脱敏掩码，前端绝不回显明文。"""
    if not raw:
        return ""
    if len(raw) > 8:
        return f"{raw[:4]}••••••••{raw[-4:]}"
    if len(raw) >= 4:
        return f"{raw[:2]}••••{raw[-2:]}"
    return "••••"


def _format_env_value(val: str) -> str:
    """按 .env 语法格式化值；含特殊字符时加双引号转义。"""
    if not val:
        return ""
    if any(ch in val for ch in (" ", "\t", "#", '"', "'")):
        escaped = val.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return val


def _upsert_env_vars(env_path: Path, updates: dict[str, str]) -> None:
    """在保留原有注释与换行风格的前提下更新 .env 指定键值。"""
    if not updates:
        return
    if env_path.exists():
        raw_text = env_path.read_text(encoding="utf-8")
        newline = "\r\n" if "\r\n" in raw_text else "\n"
        lines = raw_text.splitlines()
        trailing_newline = raw_text.endswith(("\n", "\r"))
    else:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        newline = "\n"
        lines = []
        trailing_newline = True

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        replaced = False
        for key in list(remaining.keys()):
            if re.match(rf"^\s*{re.escape(key)}\s*=", line):
                new_lines.append(f"{key}={_format_env_value(remaining.pop(key))}")
                replaced = True
                break
        if not replaced:
            new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={_format_env_value(value)}")

    out = newline.join(new_lines)
    if trailing_newline and out:
        out += newline
    env_path.write_text(out, encoding="utf-8")


def get_llm_env_status() -> LLMEnvStatusResponse:
    """读取当前生效的 LLM_API_KEY 脱敏状态与 LLM_BASE_URL。"""
    settings = get_settings()
    key = settings.llm_api_key.strip()
    return LLMEnvStatusResponse(
        has_api_key=bool(key),
        api_key_masked=_mask_api_key(key),
        llm_base_url=settings.llm_base_url.strip(),
        env_file=".env",
    )


def update_llm_env(payload: LLMEnvUpdateRequest) -> LLMEnvStatusResponse:
    """校验并写入本地 .env（同步热更新当前进程环境变量与配置缓存）。"""
    for field_val in (payload.api_key, payload.llm_base_url):
        if field_val is not None and ("\r" in field_val or "\n" in field_val):
            raise AppError(
                "E_INVALID_ENV",
                "环境变量值不能包含换行符",
                status_code=400,
            )

    updates: dict[str, str] = {}
    if payload.clear_api_key:
        updates["LLM_API_KEY"] = ""
    elif payload.api_key is not None:
        cleaned = payload.api_key.strip()
        if cleaned == "" and payload.llm_base_url is None:
            raise AppError(
                "E_INVALID_ENV",
                "密钥不能为空，如需清空请点击「清除密钥」",
                status_code=400,
            )
        if cleaned:
            updates["LLM_API_KEY"] = cleaned

    if payload.llm_base_url is not None:
        updates["LLM_BASE_URL"] = payload.llm_base_url.strip()

    if updates:
        _upsert_env_vars(_resolve_env_file(), updates)
        for key, value in updates.items():
            os.environ[key] = value
        get_settings.cache_clear()

    return get_llm_env_status()


LLMProbeExecutor = Callable[[LLMConnectionTestRequest], Awaitable[LLMConnectionTestResponse]]
_llm_probe_executor: LLMProbeExecutor | None = None


def register_llm_probe_executor(executor: LLMProbeExecutor) -> None:
    """由应用入口注入 LLMGateway 连通性探测执行器（保持 privacy 不依赖 llm）。"""
    global _llm_probe_executor
    _llm_probe_executor = executor


async def test_llm_connection(payload: LLMConnectionTestRequest) -> LLMConnectionTestResponse:
    """委托已注册的网关执行器测试当前模型配置连通性。"""
    if _llm_probe_executor is None:
        raise AppError(
            "E_LLM_PROBE_UNAVAILABLE",
            "LLM 连通性测试服务尚未初始化",
            status_code=503,
        )
    return await _llm_probe_executor(payload)
