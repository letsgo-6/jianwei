"""系统设置与脱敏规则管理路由（L4 只委托服务层，不含业务逻辑）。"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.ingest.service import validate_regex_on_dataset
from app.privacy.settings_service import (
    get_app_settings,
    get_llm_env_status,
    test_llm_connection,
    update_app_settings,
    update_llm_env,
)
from app.schemas.privacy import (
    AppSettingsPayload,
    CustomRegexValidateRequest,
    CustomRegexValidateResponse,
    LLMConnectionTestRequest,
    LLMConnectionTestResponse,
    LLMEnvStatusResponse,
    LLMEnvUpdateRequest,
)

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=AppSettingsPayload)
def get_settings_endpoint(db: Annotated[Session, Depends(get_db)]) -> AppSettingsPayload:
    """获取当前系统设置（脱敏规则开关与自定义正则）。"""
    return get_app_settings(db)


@router.put("", response_model=AppSettingsPayload)
def update_settings_endpoint(
    payload: AppSettingsPayload,
    db: Annotated[Session, Depends(get_db)],
) -> AppSettingsPayload:
    """校验并保存系统设置。"""
    return update_app_settings(db, payload)


@router.post("/redaction/validate", response_model=CustomRegexValidateResponse)
def validate_custom_regex_endpoint(
    payload: CustomRegexValidateRequest,
    db: Annotated[Session, Depends(get_db)],
) -> CustomRegexValidateResponse:
    """测试自定义正则合法性及实时命中数。"""
    return validate_regex_on_dataset(db, payload)


@router.get("/env", response_model=LLMEnvStatusResponse)
def get_llm_env_endpoint() -> LLMEnvStatusResponse:
    """获取本地 .env 中 LLM 密钥脱敏状态。"""
    return get_llm_env_status()


@router.put("/env", response_model=LLMEnvStatusResponse)
def update_llm_env_endpoint(payload: LLMEnvUpdateRequest) -> LLMEnvStatusResponse:
    """保存或更新本地 .env 中 LLM 密钥与可选 Base URL 并即时生效。"""
    return update_llm_env(payload)


@router.delete("/env/api-key", response_model=LLMEnvStatusResponse)
def clear_llm_api_key_endpoint() -> LLMEnvStatusResponse:
    """清除本地 .env 中的 LLM_API_KEY 并即时生效。"""
    return update_llm_env(LLMEnvUpdateRequest(clear_api_key=True))


@router.post("/llm/test", response_model=LLMConnectionTestResponse)
async def test_llm_connection_endpoint(
    payload: LLMConnectionTestRequest,
) -> LLMConnectionTestResponse:
    """使用草稿或已保存的 .env 密钥测试模型连通性。"""
    return await test_llm_connection(payload)
