"""B5 洞察看板、意图地图、失败热力图、会话证据精确偏移及三种极端边界态集成测试。"""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.analysis.scoring import materialize_cluster_stats
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.main import create_app
from app.models.analysis import Cluster, ClusterMember
from app.models.dataset import Conversation, Dataset, Message, RedactionStat
from app.models.job import Job, Label


def _make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str):
    data_dir = tmp_path / name
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / f'{name}.db').as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    app = create_app(enable_runner=False)

    def override_db():
        db = sf()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    return eng, sf, TestClient(app)


def test_b5_insights_drilldown_and_evidence_highlight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng, sf, client = _make_client(tmp_path, monkeypatch, "b5_main")
    now = datetime.now(UTC)
    ds_id = "ds_b5"
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    l2_a, l2_b = f"{job_id}_l2_0", f"{job_id}_l2_1"
    l1_a, l1_b = f"{job_id}_l1_a", f"{job_id}_l1_b"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="b5_drill.jsonl",
                source_format="jsonl",
                file_path="b5.jsonl",
                file_size=2048,
                row_total=12,
                row_skipped=2,
                skip_reasons={"invalid_json": 2},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        db.add(
            RedactionStat(
                id="rs_phone",
                dataset_id=ds_id,
                rule_id="phone_cn",
                hit_count=7,
            )
        )

        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name="B5 看板验收任务",
                config={"max_stage": "name"},
                status="succeeded",
                stage_current="name",
                cost_estimated=0.1,
                cost_spent=0.1,
                budget_cap=20.0,
                finished_at=now,
            )
        )
        db.flush()

        db.add_all(
            [
                Cluster(
                    id=l2_a,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label="售后退款",
                    description="退款类",
                ),
                Cluster(
                    id=l2_b,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label="订单物流",
                    description="物流类",
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                Cluster(
                    id=l1_a,
                    job_id=job_id,
                    level=1,
                    parent_id=l2_a,
                    label="退款进度查询",
                    description="催退款",
                ),
                Cluster(
                    id=l1_b,
                    job_id=job_id,
                    level=1,
                    parent_id=l2_b,
                    label="快递派送催促",
                    description="催快递",
                ),
            ]
        )
        db.flush()

        labels_by_conv: dict[str, Label] = {}
        members_map: dict[str, list[str]] = {l1_a: [], l1_b: [], l2_a: [], l2_b: []}

        for i in range(10):
            cid = f"b5_conv_{i:02d}"
            db.add(
                Conversation(
                    id=cid,
                    dataset_id=ds_id,
                    source_id=f"src_{i:02d}",
                    turn_count=2,
                    char_len=60,
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
            db.flush()
            u_text = f"我的手机号是 [手机号]，退款编号 {i} 三天了还没动静"
            a_text = "您的订单一直在处理中，请耐心等待。"
            m_u = Message(
                id=f"mu_{i}",
                conversation_id=cid,
                role="user",
                content=u_text,
                turn=1,
                redacted_at=now,
            )
            m_a = Message(
                id=f"ma_{i}",
                conversation_id=cid,
                role="assistant",
                content=a_text,
                turn=2,
                redacted_at=now,
            )
            db.add_all([m_u, m_a])
            db.flush()

            is_a = i < 6
            target_l1, target_l2 = (l1_a, l2_a) if is_a else (l1_b, l2_b)
            is_fail = i in (0, 1, 2, 6)
            ev_quote = "一直在处理中" if is_fail else "三天了还没动静"
            ev_msg_id = m_a.id if is_fail else m_u.id
            ev_src = a_text if is_fail else u_text
            ev_start = ev_src.index(ev_quote)
            ev_end = ev_start + len(ev_quote)

            lb = Label(
                id=f"lb_{i}",
                job_id=job_id,
                conversation_id=cid,
                task_summary=f"诉求摘要 {i}",
                domain="售后退款" if is_a else "订单物流",
                outcome="失败" if is_fail else "成功",
                failure_types=["F-OFF"] if is_fail else [],
                signals=["用户重复提问"] if is_fail else [],
                evidence=ev_quote,
                evidence_message_id=ev_msg_id,
                evidence_start=ev_start,
                evidence_end=ev_end,
                evidence_valid=True,
                confidence=0.92,
                prompt_version="v0.3",
            )
            db.add(lb)
            db.add(
                ClusterMember(
                    id=f"cm_{i}",
                    job_id=job_id,
                    cluster_id=target_l1,
                    conversation_id=cid,
                    membership_prob=0.95,
                    is_outlier=False,
                )
            )
            labels_by_conv[cid] = lb
            members_map[target_l1].append(cid)
            members_map[target_l2].append(cid)

        db.flush()
        materialize_cluster_stats(
            db,
            job_id=job_id,
            cluster_member_ids=members_map,
            labels_by_conv=labels_by_conv,
        )

    with client:
        # 1. 首屏 /overview 与 /heatmap 与 /map 口径一致性
        ov = client.get(f"/api/jobs/{job_id}/overview")
        assert ov.status_code == 200
        ov_j = ov.json()
        assert ov_j["kpis"]["total_conversations"] == 10
        assert ov_j["kpis"]["failure_rate"] == pytest.approx(0.4, abs=1e-4)
        assert ov_j["redactions"]["total_hits"] == 7
        assert ov_j["signals"][0]["signal"] == "用户重复提问"
        assert "退款进度查询" in ov_j["map"]["headline"]

        hm = client.get(f"/api/jobs/{job_id}/heatmap")
        assert hm.status_code == 200
        assert hm.json()["total_failures"] == 4

        mp = client.get(f"/api/jobs/{job_id}/map?signal=用户重复提问")
        assert mp.status_code == 200
        assert mp.json()["active_signal"] == "用户重复提问"

        # 2. 按信号与失败类型筛选下钻簇内会话（2 次点击到原文）
        convs_res = client.get(
            f"/api/jobs/{job_id}/clusters/{l1_a}/conversations",
            params={"outcome": "失败", "failure_type": "F-OFF", "signal": "用户重复提问"},
        )
        assert convs_res.status_code == 200
        assert convs_res.json()["total"] == 3

        # 3. 校验单条会话详情：精确字符偏移还原与上下条导航
        c_det = client.get(
            "/api/conversations/b5_conv_01",
            params={"job_id": job_id, "cluster_id": l1_a},
        )
        assert c_det.status_code == 200
        cj = c_det.json()
        assert cj["prev_conversation_id"] == "b5_conv_00"
        assert cj["next_conversation_id"] == "b5_conv_02"
        ev_msg = next(m for m in cj["messages"] if m["id"] == cj["label"]["evidence_message_id"])
        s, e = cj["label"]["evidence_start"], cj["label"]["evidence_end"]
        assert ev_msg["content"][s:e] == "一直在处理中"

        # 4. 重命名簇后，overview 与 conversation 所属簇即时同步
        ren = client.post(
            f"/api/jobs/{job_id}/clusters/overrides",
            json={"kind": "rename", "source_cluster_id": l1_a, "payload": {"name": "退款到账催促"}},
        )
        assert ren.status_code == 200
        c_det2 = client.get("/api/conversations/b5_conv_01", params={"job_id": job_id})
        assert c_det2.json()["cluster"]["label"] == "退款到账催促"
        ov2 = client.get(f"/api/jobs/{job_id}/overview")
        assert "退款到账催促" in ov2.json()["map"]["headline"]

    eng.dispose()
    get_settings.cache_clear()


@pytest.mark.parametrize("case", ["empty", "single_cluster", "all_failed"])
def test_extreme_cases_do_not_crash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    eng, sf, client = _make_client(tmp_path, monkeypatch, f"ext_{case}")
    ds_id = f"ds_{case}"
    job_id = f"job_{case}"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name=f"{case}.jsonl",
                source_format="jsonl",
                file_path="ext.jsonl",
                file_size=100,
                row_total=0 if case == "empty" else 5,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name=f"极端场景-{case}",
                config={"max_stage": "name"},
                status="succeeded",
                stage_current="name",
                cost_estimated=0.0,
                cost_spent=0.0,
                budget_cap=10.0,
            )
        )
        db.flush()

        if case != "empty":
            l2_id, l1_id = f"{job_id}_l2_0", f"{job_id}_l1_0"
            db.add(
                Cluster(
                    id=l2_id,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label="唯一大类",
                    description="单大类",
                )
            )
            db.flush()
            db.add(
                Cluster(
                    id=l1_id,
                    job_id=job_id,
                    level=1,
                    parent_id=l2_id,
                    label="唯一簇",
                    description="单簇",
                )
            )
            db.flush()
            labels_map: dict[str, Label] = {}
            mem_map: dict[str, list[str]] = {l1_id: [], l2_id: []}
            for i in range(5):
                cid = f"ec_{case}_{i}"
                db.add(
                    Conversation(
                        id=cid,
                        dataset_id=ds_id,
                        source_id=f"s_{i}",
                        turn_count=1,
                        char_len=10,
                        truncated=False,
                        meta={},
                    )
                )
                db.flush()
                outcome = "失败" if case == "all_failed" else "成功"
                lb = Label(
                    id=f"elb_{i}",
                    job_id=job_id,
                    conversation_id=cid,
                    task_summary="测试摘要",
                    domain="唯一",
                    outcome=outcome,
                    failure_types=["F-HAL"] if case == "all_failed" else [],
                    signals=["投诉"] if case == "all_failed" else [],
                    evidence="",
                    confidence=0.9,
                    evidence_valid=False,
                    prompt_version="v0.3",
                )
                db.add(lb)
                db.add(
                    ClusterMember(
                        id=f"ecm_{i}",
                        job_id=job_id,
                        cluster_id=l1_id,
                        conversation_id=cid,
                        membership_prob=1.0,
                        is_outlier=False,
                    )
                )
                labels_map[cid] = lb
                mem_map[l1_id].append(cid)
                mem_map[l2_id].append(cid)
            db.flush()
            materialize_cluster_stats(
                db,
                job_id=job_id,
                cluster_member_ids=mem_map,
                labels_by_conv=labels_map,
            )
        else:
            db.commit()

    with client:
        ov = client.get(f"/api/jobs/{job_id}/overview")
        assert ov.status_code == 200
        mp = client.get(f"/api/jobs/{job_id}/map")
        assert mp.status_code == 200
        assert mp.json()["headline"]
        hm = client.get(f"/api/jobs/{job_id}/heatmap")
        assert hm.status_code == 200
        if case == "all_failed":
            assert ov.json()["kpis"]["failure_rate"] == 1.0
        if case == "empty":
            assert ov.json()["kpis"]["total_conversations"] == 0

    eng.dispose()
    get_settings.cache_clear()
