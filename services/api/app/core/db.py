"""数据库连接、SQLite WAL 配置与会话管理。"""

from collections.abc import Generator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """SQLAlchemy 2.0 声明式基类。"""


def _configure_sqlite_connection(dbapi_connection: Any, _connection_record: Any) -> None:
    """为每个 SQLite 连接注入固定 PRAGMA（WAL、超时、外键）。"""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA busy_timeout=5000;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()


def create_db_engine(database_url: str | None = None) -> Engine:
    """创建数据库引擎；若为 SQLite 则确保父目录存在并绑定 WAL PRAGMA。"""
    url = database_url or get_settings().resolved_database_url
    connect_args: dict[str, Any] = {}
    is_sqlite = url.startswith("sqlite")
    if is_sqlite:
        connect_args["check_same_thread"] = False
        # 若为文件型 SQLite（非 :memory:），确保父目录存在
        if url.startswith("sqlite:///") and not url.endswith(":memory:"):
            db_file = Path(url.removeprefix("sqlite:///"))
            db_file.parent.mkdir(parents=True, exist_ok=True)

    db_engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )
    if is_sqlite:
        event.listen(db_engine, "connect", _configure_sqlite_connection)
    return db_engine


engine = create_db_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖注入用数据库会话生成器。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_health(target_engine: Engine | None = None) -> dict[str, Any]:
    """执行轻量数据库连通性与 WAL 模式探活。"""
    eng = target_engine or engine
    with eng.connect() as conn:
        conn.execute(text("SELECT 1"))
        journal_mode = None
        if eng.dialect.name == "sqlite":
            journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        return {
            "dialect": eng.dialect.name,
            "journal_mode": journal_mode,
        }
