"""SQLite WAL 配置与全量 19 张物理表建表测试。"""

from pathlib import Path

from sqlalchemy import inspect, text

import app.models  # noqa: F401
from app.core.db import Base, create_db_engine

EXPECTED_TABLES = {
    "datasets",
    "conversations",
    "messages",
    "redaction_stats",
    "jobs",
    "job_stages",
    "label_tasks",
    "labels",
    "embeddings",
    "clusters",
    "cluster_members",
    "cluster_stats",
    "cluster_overrides",
    "opportunities",
    "eval_cases",
    "llm_calls",
    "gold_annotations",
    "eval_runs",
    "app_settings",
}


def test_sqlite_wal_and_all_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "wal_test.db"
    eng = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)

    with eng.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar()
        assert journal_mode == "wal"
        assert foreign_keys == 1

    inspector = inspect(eng)
    actual_tables = set(inspector.get_table_names())
    assert EXPECTED_TABLES.issubset(actual_tables)
    assert len(EXPECTED_TABLES) == 19
    eng.dispose()
