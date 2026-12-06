"""系统设置与脱敏规则管理路由（L4 只委托服务层，不含业务逻辑）。"""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.ingest.service import validate_regex_on_dataset
from app.privacy.settings_service import get_app_settings, update_app_settings
from app.schemas.privacy import (
    AppSettingsPayload,
    CustomRegexValidateRequest,
    CustomRegexValidateResponse,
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
