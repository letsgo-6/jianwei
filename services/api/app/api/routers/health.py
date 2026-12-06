"""健康检查路由。"""

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.db import check_db_health
from app.schemas.health import DatabaseHealth, HealthResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """检查服务与数据库（含 SQLite WAL 模式）状态。"""
    settings = get_settings()
    db_info = check_db_health()
    return HealthResponse(
        status="ok",
        version=settings.app_version,
        db=DatabaseHealth(
            dialect=str(db_info["dialect"]),
            journal_mode=db_info.get("journal_mode"),
        ),
    )
