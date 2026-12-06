"""1 万条会话场景下 /overview、/map、/heatmap 首屏响应 ≤ 3 秒性能验收测试。"""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.main import create_app
from app.models.analysis import Cluster, ClusterMember, ClusterStat
from app.models.dataset import Conversation, Dataset
from app.models.job import Job, Label


def test_overview_10k_under_3_seconds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "scale10k"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'scale10k.db').as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    now = datetime.now(UTC)
    ds_id = "ds_ov10k"
    job_id = f"job_{uuid.uuid4().hex[:10]}"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="scale10k.jsonl",
                source_format="jsonl",
                file_path="s.jsonl",
                file_size=4096,
                row_total=10_000,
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
                name="1万条看板压测",
                config={"max_stage": "name", "clustering": {"tail_share_threshold": 0.005}},
                status="succeeded",
                stage_current="name",
                cost_estimated=1.0,
                cost_spent=1.0,
                budget_cap=60.0,
                finished_at=now,
            )
        )
        db.flush()

        # 构造 10 个 L2 大类 × 30 个 L1 簇 + 物化 cluster_stats
        l2_ids = [f"{job_id}_l2_{i:02d}" for i in range(10)]
        l1_ids = [f"{job_id}_l1_{i:02d}" for i in range(30)]
        db.add_all(
            [
                Cluster(
                    id=lid,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label=f"大类{idx}",
                    description="测试",
                )
                for idx, lid in enumerate(l2_ids)
            ]
        )
        db.flush()
        db.add_all(
            [
                Cluster(
                    id=cid,
                    job_id=job_id,
                    level=1,
                    parent_id=l2_ids[idx % 10],
                    label=f"细分意图{idx}",
                    description="测试描述",
                )
                for idx, cid in enumerate(l1_ids)
            ]
        )
        db.flush()

        convs, lbls, mems = [], [], []
        for i in range(10_000):
            cid = f"ov10k_{i:05d}"
            convs.append(
                {
                    "id": cid,
                    "dataset_id": ds_id,
                    "source_id": f"src_{i}",
                    "turn_count": 2,
                    "char_len": 32,
                    "truncated": False,
                    "meta": {},
                    "created_at": now,
                }
            )
            lbls.append(
                {
                    "id": f"lbl10k_{i:05d}",
                    "job_id": job_id,
                    "conversation_id": cid,
                    "task_summary": f"第 {i % 30} 簇典型诉求",
                    "domain": "综合",
                    "outcome": "失败" if i % 4 == 0 else "成功",
                    "failure_types": ["F-OFF"] if i % 4 == 0 else [],
                    "signals": ["用户重复提问"] if i % 5 == 0 else [],
                    "evidence": "典型诉求",
                    "confidence": 0.9,
                    "evidence_valid": True,
                    "prompt_version": "v0.3",
                    "created_at": now,
                }
            )
            mems.append(
                {
                    "id": f"cm10k_{i:05d}",
                    "job_id": job_id,
                    "cluster_id": l1_ids[i % 30],
                    "conversation_id": cid,
                    "membership_prob": 0.9,
                    "is_outlier": False,
                }
            )
            if len(convs) >= 2000:
                db.execute(insert(Conversation), convs)
                convs.clear()
        if convs:
            db.execute(insert(Conversation), convs)
        db.flush()
        for start in range(0, 10_000, 2000):
            db.execute(insert(Label), lbls[start : start + 2000])
            db.execute(insert(ClusterMember), mems[start : start + 2000])

        # 写入物化统计（模拟 name 阶段结束态）
        for idx, cid in enumerate(l1_ids):
            cnt = 334 if idx < 10 else 333
            db.add(
                ClusterStat(
                    id=f"cs_l1_{idx}",
                    job_id=job_id,
                    cluster_id=cid,
                    size=cnt,
                    share=round(cnt / 10_000, 6),
                    success_rate=0.75,
                    partial_rate=0.0,
                    failure_rate=0.25,
                    unknown_rate=0.0,
                    dsat_rate=0.2,
                    signal_breakdown={"用户重复提问": 66},
                    failure_breakdown={"F-OFF": 83},
                    sample_conversation_ids=[f"ov10k_{idx:05d}"],
                    value_weight=3.0,
                )
            )
        for idx, lid in enumerate(l2_ids):
            db.add(
                ClusterStat(
                    id=f"cs_l2_{idx}",
                    job_id=job_id,
                    cluster_id=lid,
                    size=1000,
                    share=0.1,
                    success_rate=0.75,
                    partial_rate=0.0,
                    failure_rate=0.25,
                    unknown_rate=0.0,
                    dsat_rate=0.2,
                    signal_breakdown={"用户重复提问": 200},
                    failure_breakdown={"F-OFF": 250},
                    sample_conversation_ids=[f"ov10k_{idx:05d}"],
                    value_weight=3.0,
                )
            )
        db.commit()

    app = create_app(enable_runner=False)

    def override_db():
        db = sf()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        t0 = time.perf_counter()
        ov = client.get(f"/api/jobs/{job_id}/overview")
        ov_sec = time.perf_counter() - t0
        assert ov.status_code == 200
        assert ov.json()["totals"]["labeled"] == 10_000
        assert ov_sec <= 3.0, f"/overview 1 万条超时：{ov_sec:.3f}s"

        t1 = time.perf_counter()
        mp = client.get(f"/api/jobs/{job_id}/map")
        hm = client.get(f"/api/jobs/{job_id}/heatmap")
        rest_sec = time.perf_counter() - t1
        assert mp.status_code == 200 and hm.status_code == 200
        assert rest_sec <= 3.0

    eng.dispose()
    get_settings.cache_clear()
