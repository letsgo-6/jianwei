"""应用配置管理，基于 pydantic-settings 从环境变量与 .env 加载。"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _resolve_project_root() -> Path:
    """向上查找包含 docker-compose.yml 的项目根目录，容器内回退至 /app。"""
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "docker-compose.yml").is_file():
            return parent
    return current.parents[2]


_DEFAULT_ROOT = _resolve_project_root()
_DEFAULT_DATA_DIR = _DEFAULT_ROOT / "data"


class Settings(BaseSettings):
    """全局运行配置。"""

    model_config = SettingsConfigDict(
        env_file=str(_DEFAULT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "见微 API"
    app_version: str = "0.1.0"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    worker_mode: str = "embedded"
    log_level: str = "INFO"

    data_dir: Path = Field(default=_DEFAULT_DATA_DIR)
    database_url: str | None = None
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    llm_base_url: str = ""
    llm_api_key: str = ""

    @property
    def resolved_data_dir(self) -> Path:
        """解析并确保数据目录及子目录存在。"""
        base = self.data_dir if self.data_dir.is_absolute() else (_DEFAULT_ROOT / self.data_dir)
        base = base.resolve()
        for sub in ("uploads", "exports", "embeddings"):
            (base / sub).mkdir(parents=True, exist_ok=True)
        return base

    @property
    def resolved_database_url(self) -> str:
        """返回生效的数据库连接字符串；相对 SQLite 路径统一锚定至项目根目录。"""
        if self.database_url:
            if self.database_url.startswith("sqlite:///") and not self.database_url.endswith(
                ":memory:"
            ):
                raw_path = self.database_url.removeprefix("sqlite:///")
                if raw_path and not raw_path.startswith("/") and not Path(raw_path).is_absolute():
                    anchored = (_DEFAULT_ROOT / raw_path).resolve().as_posix()
                    return f"sqlite:///{anchored}"
            return self.database_url
        db_path = (self.resolved_data_dir / "app.db").as_posix()
        return f"sqlite:///{db_path}"

    @property
    def cors_origin_list(self) -> list[str]:
        """将逗号分隔的 CORS_ORIGINS 转为列表。"""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """返回缓存的应用配置实例。"""
    settings = Settings()
    # 触发目录创建，保证运行期目录可用
    _ = settings.resolved_data_dir
    return settings
