"""隐私脱敏与设置接口端到端集成测试（确认原文不落库，redaction_stats 落库）。"""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.main import create_app
from app.models.dataset import Conversation, Message, RedactionStat


@pytest.fixture()
def isolated_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'test_redaction.db').as_posix()}"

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


def test_redaction_preview_commit_no_raw_pii_in_db(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, session_factory = isolated_client

    sample_path = (
        Path(__file__).resolve().parents[2] / "data" / "samples" / "wildchat_zh_sample.jsonl"
    )
    with sample_path.open("rb") as f:
        up = client.post(
            "/api/datasets",
            files={"file": ("wildchat_zh_sample.jsonl", f, "application/jsonl")},
        )
    assert up.status_code == 201
    ds_id = up.json()["dataset_id"]
    mapping = up.json()["detected_schema"]["mapping"]

    m_resp = client.post(f"/api/datasets/{ds_id}/mapping", json={"mapping": mapping})
    assert m_resp.status_code == 200

    # 1. 实时流式脱敏预览（不修改 DB）
    prev = client.post(f"/api/datasets/{ds_id}/redaction/preview", json={})
    assert prev.status_code == 200
    prev_data = prev.json()
    assert prev_data["total_hits"] >= 3
    assert any("[手机号]" in item["redacted"] for item in prev_data["items"])
    assert any("[邮箱]" in item["redacted"] for item in prev_data["items"])
    stats_by_id = {s["rule_id"]: s for s in prev_data["stats"]}
    assert stats_by_id["address_cn"]["enabled"] is False
    assert stats_by_id["address_cn"]["hit_count"] >= 2

    # 2. 确认入库后，DB 中绝不含明文手机号和邮箱，redaction_stats 准确记录
    com = client.post(f"/api/datasets/{ds_id}/commit", json={"sample_mode": "full"})
    assert com.status_code == 200
    com_data = com.json()
    assert com_data["total_redactions"] >= 3

    with session_factory() as db:
        contents = list(
            db.scalars(
                select(Message.content)
                .join(Conversation)
                .where(Conversation.dataset_id == ds_id)
            ).all()
        )
        joined = "\n".join(contents)
        assert "13812345678" not in joined
        assert "user01@example.com" not in joined
        assert "[手机号]" in joined
        assert "[邮箱]" in joined

        stat_rows = list(
            db.scalars(
                select(RedactionStat).where(RedactionStat.dataset_id == ds_id)
            ).all()
        )
        stat_map = {r.rule_id: r.hit_count for r in stat_rows}
        assert stat_map.get("phone_cn", 0) >= 1
        assert stat_map.get("email", 0) >= 2


def test_settings_persistence_and_custom_regex_validate(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _ = isolated_client

    get_resp = client.get("/api/settings")
    assert get_resp.status_code == 200
    rules = get_resp.json()["redaction_rules"]
    assert len(rules) == 5

    val_resp = client.post(
        "/api/settings/redaction/validate",
        json={"name": "工号", "regex": r"\bEMP\d{6}\b", "placeholder": "[工号]"},
    )
    assert val_resp.status_code == 200
    assert val_resp.json()["valid"] is True
    assert val_resp.json()["hit_count"] == 20

    rules.append(
        {
            "id": "custom_emp",
            "name": "工号",
            "regex": r"\bEMP\d{6}\b",
            "placeholder": "[工号]",
            "enabled": True,
            "order": 100,
            "builtin": False,
        }
    )
    put_resp = client.put("/api/settings", json={"redaction_rules": rules})
    assert put_resp.status_code == 200
    assert len(put_resp.json()["redaction_rules"]) == 6

    get_resp2 = client.get("/api/settings")
    assert len(get_resp2.json()["redaction_rules"]) == 6
