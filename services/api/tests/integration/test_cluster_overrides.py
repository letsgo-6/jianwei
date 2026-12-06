"""人工叠加修正（rename/merge/move/exclude）、其他长尾折叠与 cluster_stats 同步验收测试。"""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.analysis.scoring import materialize_cluster_stats
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.main import create_app
from app.models.analysis import Cluster, ClusterMember, ClusterStat
from app.models.dataset import Conversation, Dataset
from app.models.job import Job, Label


def _seed_override_fixture(sf: sessionmaker[Session]) -> tuple[str, dict[str, str]]:
    """构造 250 条会话：2 大常规簇（130 + 119）+ 1 个占比 0.4%(1/250 < 0.5%) 的长尾小簇。"""
    now = datetime.now(UTC)
    ds_id = "ds_ov"
    job_id = f"job_{uuid.uuid4().hex[:10]}"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="overrides.jsonl",
                source_format="jsonl",
                file_path="ov.jsonl",
                file_size=1024,
                row_total=250,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()

        for i in range(250):
            db.add(
                Conversation(
                    id=f"cov_c_{i:03d}",
                    dataset_id=ds_id,
                    source_id=f"src_{i}",
                    turn_count=2,
                    char_len=30,
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
        db.flush()

        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name="覆盖同步验收",
                config={
                    "max_stage": "name",
                    "clustering": {"tail_share_threshold": 0.005},
                },
                status="succeeded",
                stage_current="name",
                cost_estimated=0.1,
                cost_spent=0.1,
                budget_cap=20.0,
            )
        )
        db.flush()

        l2_a = f"{job_id}_l2_0"
        l2_b = f"{job_id}_l2_1"
        l1_a = f"{job_id}_l1_a"
        l1_b = f"{job_id}_l1_b"
        l1_tail = f"{job_id}_l1_tail"

        db.add_all(
            [
                Cluster(
                    id=l2_a,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label="售后退款",
                    description="退款大类",
                ),
                Cluster(
                    id=l2_b,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label="订单物流",
                    description="物流大类",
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
                    label="退款进度",
                    description="退款未到账",
                ),
                Cluster(
                    id=l1_b,
                    job_id=job_id,
                    level=1,
                    parent_id=l2_b,
                    label="快递催件",
                    description="包裹未揽收",
                ),
                Cluster(
                    id=l1_tail,
                    job_id=job_id,
                    level=1,
                    parent_id=l2_b,
                    label="偏远地区停运",
                    description="极低频长尾",
                ),
            ]
        )
        db.flush()

        labels_by_conv: dict[str, Label] = {}
        members_map: dict[str, list[str]] = {
            l1_a: [],
            l1_b: [],
            l1_tail: [],
            l2_a: [],
            l2_b: [],
        }

        for i in range(250):
            cid = f"cov_c_{i:03d}"
            if i < 130:
                target_l1, target_l2 = l1_a, l2_a
                outcome = "失败" if i < 65 else "成功"  # fail=50%
            elif i < 249:
                target_l1, target_l2 = l1_b, l2_b
                outcome = "成功"  # fail=0%
            else:
                target_l1, target_l2 = l1_tail, l2_b
                outcome = "失败"  # 1/250 = 0.4% < 0.5% -> 折叠入「其他」

            lb = Label(
                id=f"lbl_{i:03d}",
                job_id=job_id,
                conversation_id=cid,
                task_summary=f"摘要 {i}",
                domain="测试域",
                outcome=outcome,
                failure_types=["F-OFF"] if outcome == "失败" else [],
                signals=["投诉"] if outcome == "失败" else [],
                evidence=f"摘要 {i}",
                confidence=0.9,
                evidence_valid=True,
                prompt_version="v0.3",
            )
            db.add(lb)
            db.add(
                ClusterMember(
                    id=f"cm_{i:03d}",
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

    return job_id, {
        "l2_a": l2_a,
        "l2_b": l2_b,
        "l1_a": l1_a,
        "l1_b": l1_b,
        "l1_tail": l1_tail,
    }


def test_overrides_and_other_bucket_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'ov.db').as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    job_id, ids = _seed_override_fixture(sf)
    test_app = create_app(enable_runner=False)

    def override_db():
        db = sf()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = override_db
    with TestClient(test_app) as client:
        # 1. 验证 < 0.5% 的长尾簇折叠入「其他」但底层可展开查看详情与会话
        r0 = client.get(f"/api/jobs/{job_id}/clusters")
        assert r0.status_code == 200
        tree0 = r0.json()
        assert tree0["other_bucket"]["size"] == 1
        assert [c["id"] for c in tree0["other_bucket"]["children"]] == [ids["l1_tail"]]

        r_other = client.get(f"/api/jobs/{job_id}/clusters/__other__")
        assert r_other.status_code == 200
        assert len(r_other.json()["children_clusters"]) == 1
        r_tail_convs = client.get(f"/api/jobs/{job_id}/clusters/{ids['l1_tail']}/conversations")
        assert r_tail_convs.status_code == 200
        assert r_tail_convs.json()["total"] == 1

        # 2. 重命名 l1_a，验证接口反映新名而机器 clusters 表仍保留原名
        r_ren = client.post(
            f"/api/jobs/{job_id}/clusters/overrides",
            json={
                "kind": "rename",
                "source_cluster_id": ids["l1_a"],
                "payload": {"name": "退款到账催促（已修订）"},
            },
        )
        assert r_ren.status_code == 200
        flat_l1 = [c for g in r_ren.json()["level2"] for c in g["children"]]
        renamed = next(c for c in flat_l1 if c["id"] == ids["l1_a"])
        assert renamed["label"] == "退款到账催促（已修订）"
        assert renamed["failure_rate"] == pytest.approx(0.5, abs=1e-4)

        with sf() as db:
            machine_row = db.get(Cluster, ids["l1_a"])
            assert machine_row is not None
            assert machine_row.label == "退款进度"  # 机器表不可变

        # 3. 移动 1 条会话（cov_c_130 从 l1_b 移至 l1_a），验证 l1_a 失败率变化并同步 cluster_stats
        r_move = client.post(
            f"/api/jobs/{job_id}/clusters/overrides",
            json={
                "kind": "move",
                "conversation_id": "cov_c_130",
                "target_cluster_id": ids["l1_a"],
            },
        )
        assert r_move.status_code == 200
        flat_l1 = [c for g in r_move.json()["level2"] for c in g["children"]]
        moved_a = next(c for c in flat_l1 if c["id"] == ids["l1_a"])
        assert moved_a["size"] == 131
        assert moved_a["failure_rate"] == pytest.approx(65 / 131, abs=1e-4)

        # 4. 合并 l1_b -> l1_a，验证合并后 l1_a 占比与失败率以及 cluster_stats 同步更新
        r_merge = client.post(
            f"/api/jobs/{job_id}/clusters/overrides",
            json={
                "kind": "merge",
                "source_cluster_id": ids["l1_b"],
                "target_cluster_id": ids["l1_a"],
            },
        )
        assert r_merge.status_code == 200
        flat_l1 = [c for g in r_merge.json()["level2"] for c in g["children"]]
        merged_a = next(c for c in flat_l1 if c["id"] == ids["l1_a"])
        assert merged_a["size"] == 249
        assert merged_a["share"] == pytest.approx(249 / 250, abs=1e-4)
        assert merged_a["failure_rate"] == pytest.approx(65 / 249, abs=1e-4)

        with sf() as db:
            stat_a = db.scalar(
                select(ClusterStat).where(
                    ClusterStat.job_id == job_id,
                    ClusterStat.cluster_id == ids["l1_a"],
                )
            )
            assert stat_a is not None
            assert stat_a.size == 249
            assert stat_a.share == pytest.approx(249 / 250, abs=1e-4)
            assert stat_a.failure_rate == pytest.approx(65 / 249, abs=1e-4)

    eng.dispose()
    get_settings.cache_clear()
