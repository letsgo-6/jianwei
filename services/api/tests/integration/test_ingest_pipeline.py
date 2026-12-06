"""数据集端到端集成测试（WildChat / JSON / CSV）与 1 万条导入 ≤ 30 秒性能测试。"""

import json
import time
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.main import create_app
from app.models.dataset import Conversation, Message


@pytest.fixture()
def isolated_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    """构建隔离的临时 SQLite DB 与上传目录，避免污染开发库。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'test_ingest.db').as_posix()}"

    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    testing_session = sessionmaker(
        bind=eng, autoflush=False, autocommit=False, expire_on_commit=False
    )

    test_app = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = override_get_db
    with TestClient(test_app) as client:
        yield client, testing_session

    eng.dispose()
    get_settings.cache_clear()


def test_full_ingest_pipeline_wildchat_and_csv(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, session_factory = isolated_client

    # 1. 上传内置 WildChat 中文样本（20 正常 + 3 坏行）
    sample_path = (
        Path(__file__).resolve().parents[2] / "data" / "samples" / "wildchat_zh_sample.jsonl"
    )
    with sample_path.open("rb") as f:
        up_resp = client.post(
            "/api/datasets",
            files={"file": ("wildchat_zh_sample.jsonl", f, "application/jsonl")},
        )
    assert up_resp.status_code == 201
    up_data = up_resp.json()
    assert up_data["detected_format"] == "wildchat"
    assert up_data["requires_manual"] is False
    dataset_id = up_data["dataset_id"]

    # 2. 获取建议映射
    sug_resp = client.get(f"/api/datasets/{dataset_id}/mapping/suggest")
    assert sug_resp.status_code == 200
    sug_data = sug_resp.json()
    assert sug_data["mapping"]["messages_field"] == "conversation"

    # 3. 确认映射并获取 5 条渲染预览与坏行统计
    map_resp = client.post(
        f"/api/datasets/{dataset_id}/mapping",
        json={"mapping": sug_data["mapping"]},
    )
    assert map_resp.status_code == 200
    map_data = map_resp.json()
    assert len(map_data["preview"]) == 5
    assert map_data["row_skipped"] == 3
    assert map_data["skip_reasons"] == {
        "invalid_json": 1,
        "empty_conversation": 1,
        "missing_content": 1,
    }
    assert "```python\nimport pandas as pd" in map_data["preview"][1]["messages"][1]["content"]

    # 4. 提交全量入库
    commit_resp = client.post(
        f"/api/datasets/{dataset_id}/commit",
        json={"sample_mode": "full"},
    )
    assert commit_resp.status_code == 200
    commit_data = commit_resp.json()
    assert commit_data["committed_conversations"] == 20
    assert commit_data["row_skipped"] == 3

    # 5. 查询数据集列表
    list_resp = client.get("/api/datasets")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    # 6. 测试 CSV 扁平多行聚合 + 随机采样
    csv_bytes = (
        "session_id,role,text,turn,ts\n"
        "s1,user,第一轮问题,1,2026-11-01 08:00:00\n"
        "s1,assistant,第一轮回答,2,2026-11-01 08:00:05\n"
        "s2,user,第二条问题,1,2026-11-01 09:00:00\n"
        "s3,user,第三条问题,1,2026-11-01 10:00:00\n"
    ).encode()
    csv_up = client.post(
        "/api/datasets",
        files={"file": ("kefu.csv", csv_bytes, "text/csv")},
    )
    assert csv_up.status_code == 201
    csv_id = csv_up.json()["dataset_id"]
    csv_sug = client.get(f"/api/datasets/{csv_id}/mapping/suggest").json()
    assert csv_sug["detected_format"] == "tabular"
    client.post(f"/api/datasets/{csv_id}/mapping", json={"mapping": csv_sug["mapping"]})
    csv_commit = client.post(
        f"/api/datasets/{csv_id}/commit",
        json={"sample_mode": "random", "sample_size": 2},
    )
    assert csv_commit.status_code == 200
    assert csv_commit.json()["committed_conversations"] == 2

    with session_factory() as db:
        msg_count = db.scalar(
            select(func.count()).select_from(Message).join(Conversation).where(
                Conversation.dataset_id == dataset_id
            )
        )
        assert msg_count == 42


def test_10k_wildchat_import_under_30_seconds(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
    tmp_path: Path,
) -> None:
    """验收项：1 万条 WildChat 中文对话导入 ≤ 30 秒。"""
    client, session_factory = isolated_client
    big_file = tmp_path / "wildchat_10k.jsonl"

    with big_file.open("w", encoding="utf-8") as f:
        for i in range(10_000):
            rec = {
                "conversation_hash": f"wc10k_{i}",
                "timestamp": "2026-11-01T10:00:00Z",
                "conversation": [
                    {"role": "user", "content": f"第 {i} 条咨询：我的订单退款进度到哪一步了？"},
                    {
                        "role": "assistant",
                        "content": "您好，订单正在财务审核中，预计 1–3 个工作日到账。",
                    },
                ],
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    t0 = time.perf_counter()
    with big_file.open("rb") as f:
        up = client.post(
            "/api/datasets",
            files={"file": ("wildchat_10k.jsonl", f, "application/jsonl")},
        )
    assert up.status_code == 201
    dataset_id = up.json()["dataset_id"]
    mapping = up.json()["detected_schema"]["mapping"]

    prev = client.post(f"/api/datasets/{dataset_id}/mapping", json={"mapping": mapping})
    assert prev.status_code == 200
    assert prev.json()["valid_conversations"] == 10_000

    commit = client.post(f"/api/datasets/{dataset_id}/commit", json={"sample_mode": "full"})
    elapsed = time.perf_counter() - t0

    assert commit.status_code == 200
    assert commit.json()["committed_conversations"] == 10_000
    assert commit.json()["committed_messages"] == 20_000
    assert elapsed <= 30.0, f"1 万条导入耗时 {elapsed:.2f}s，超过 30s 上限"

    with session_factory() as db:
        count = db.scalar(
            select(func.count()).select_from(Conversation).where(
                Conversation.dataset_id == dataset_id
            )
        )
        assert count == 10_000
