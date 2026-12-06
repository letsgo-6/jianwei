"""路由公共依赖注入。"""

from app.core.db import get_db

__all__ = ["get_db"]
