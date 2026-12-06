"""健康检查响应模型。"""

from pydantic import BaseModel


class DatabaseHealth(BaseModel):
    """数据库探活状态。"""

    dialect: str
    journal_mode: str | None = None


class HealthResponse(BaseModel):
    """GET /api/health 响应体。"""

    status: str
    version: str
    db: DatabaseHealth
