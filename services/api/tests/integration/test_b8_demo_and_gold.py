"""B8 演示数据集（100 条）、黄金标注集（200 条）与 seed_demo 幂等填充集成测试。"""

import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

import app.models  # noqa: E402, F401
from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, create_db_engine  # noqa: E402
from app.models.analysis import Cluster, Opportunity  # noqa: E402
from app.models.dataset import Conversation, Dataset  # noqa: E402
from app.models.eval import EvalCase  # noqa: E402
from app.models.job import Job, JobStage  # noqa: E402
from scripts.eval_labels import run_evaluation  # noqa: E402
from scripts.seed_demo import DEMO_DATASET_ID, DEMO_JOB_ID, seed_demo_data  # noqa: E402

_DEMO_PATH = _API_ROOT / "data" / "demo" / "demo_100.jsonl"
_GOLD_PATH = _API_ROOT / "data" / "gold" / "gold_200.jsonl"


def test_b8_demo_100_and_gold_200_datasets_valid() -> None:
    """校验演示数据精确 100 条与黄金标注集精确 200 条，且覆盖全部 6 类失败与核心领域。"""
    demo_lines = [ln for ln in _DEMO_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(demo_lines) == 100
    demo_rows = [json.loads(ln) for ln in demo_lines]
    assert all(r.get("conversation_id") and r.get("messages") for r in demo_rows)

    gold_lines = [ln for ln in _GOLD_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(gold_lines) == 200
    gold_rows = [json.loads(ln) for ln in gold_lines]
    all_failures = {ft for r in gold_rows for ft in r.get("failure_types", [])}
    assert {"F-HAL", "F-REF", "F-INT", "F-TOOL", "F-KNO", "F-OFF"}.issubset(all_failures)


@pytest.mark.asyncio
async def test_b8_eval_labels_on_gold_200() -> None:
    """校验 eval_labels.py 可直接对 200 条黄金标注集跑通并达到 B3 门槛。"""
    res = await run_evaluation(
        prompt_version="v0.3",
        provider_name="mock",
        calibration_path=_GOLD_PATH,
        write_db=False,
    )
    assert res["sample_size"] == 200
    assert float(res["domain_accuracy"]) >= 0.85
    assert float(res["kappa"]) >= 0.75
    assert float(res["evidence_valid_rate"]) == 1.0


@pytest.mark.asyncio
async def test_b8_seed_demo_idempotent_and_complete(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """校验 seed_demo_data 在空库一键生成只读 demo 报告，且重复调用保持幂等。"""
    db_file = tmp_path / "seed_demo_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        first = await seed_demo_data(sf, demo_path=_DEMO_PATH, reset=False)
        assert first["status"] == "seeded"
        assert first["conversations"] == 100
        assert int(first["clusters_l1"]) >= 4
        assert int(first["opportunities"]) >= 3
        assert int(first["eval_cases_primary"]) >= 4
        assert int(first["eval_cases_confirmed"]) >= 2

        with sf() as db:
            ds = db.get(Dataset, DEMO_DATASET_ID)
            job = db.get(Job, DEMO_JOB_ID)
            assert ds is not None
            assert job is not None
            assert job.is_demo is True
            assert job.status == "succeeded"

            stages = list(db.scalars(select(JobStage).where(JobStage.job_id == DEMO_JOB_ID)).all())
            assert len(stages) == 7
            assert all(s.status == "succeeded" for s in stages)

            convs = list(
                db.scalars(
                    select(Conversation).where(Conversation.dataset_id == DEMO_DATASET_ID)
                ).all()
            )
            assert len(convs) == 100
            clusters = list(
                db.scalars(select(Cluster).where(Cluster.job_id == DEMO_JOB_ID)).all()
            )
            assert len(clusters) >= 4
            opps = list(
                db.scalars(select(Opportunity).where(Opportunity.job_id == DEMO_JOB_ID)).all()
            )
            assert any(o.status == "adopted" for o in opps)
            evals = list(
                db.scalars(select(EvalCase).where(EvalCase.job_id == DEMO_JOB_ID)).all()
            )
            assert any(e.status == "confirmed" for e in evals)

        # 二次幂等调用不重复生成
        second = await seed_demo_data(sf, demo_path=_DEMO_PATH, reset=False)
        assert second["status"] == "already_exists"
        assert second["job_id"] == DEMO_JOB_ID
    finally:
        eng.dispose()
        get_settings.cache_clear()
