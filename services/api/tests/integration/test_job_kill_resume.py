"""真实子进程 kill 断点续跑验收测试（验证已完 unit 不重跑、成本不重复计）。"""

import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.core.db import Base, create_db_engine
from app.jobs.stages import PIPELINE_STAGES
from app.models.dataset import Conversation, Dataset, Message
from app.models.job import Job, JobStage

_WORKER_SCRIPT = """
import asyncio
import sys
from pathlib import Path
from sqlalchemy.orm import sessionmaker

from app.core.db import create_db_engine
from app.jobs.runner import JobRunner
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.schemas.privacy import ModelRoutingConfig

db_url = sys.argv[1]
job_id = sys.argv[2]
cache_db = Path(sys.argv[3])

eng = create_db_engine(db_url)
SessionFactory = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

def gw_factory(_db, _job):
    return LLMGateway(
        provider=MockLLMProvider(latency_sec=0.05),
        routing=ModelRoutingConfig(provider="mock", cheap="mock"),
        cache=LLMCache(cache_db),
        session_factory=SessionFactory,
        retry_delays=(0.01, 0.02),
    )

async def main():
    runner = JobRunner(session_factory=SessionFactory, gateway_factory=gw_factory)
    recovered = runner.recover_interrupted_jobs()
    if job_id in recovered or True:
        await runner.run_job(job_id)

asyncio.run(main())
"""


def test_real_subprocess_kill_and_resume(tmp_path: Path) -> None:
    db_file = tmp_path / "kill_resume.db"
    cache_file = tmp_path / "llm_cache.sqlite"
    db_url = f"sqlite:///{db_file.as_posix()}"

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    now = datetime.now(UTC)

    from sqlalchemy.orm import sessionmaker

    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    ds_id = "ds_kill"
    job_id = "job_kill"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="kill_test.jsonl",
                source_format="jsonl",
                file_path=str(tmp_path / "dummy.jsonl"),
                file_size=1024,
                row_total=60,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        for i in range(60):
            cid = f"c_kr_{i:03d}"
            db.add(
                Conversation(
                    id=cid,
                    dataset_id=ds_id,
                    source_id=f"src_{i}",
                    turn_count=2,
                    char_len=40,
                    truncated=False,
                    meta={},
                )
            )
            db.flush()
            db.add(
                Message(
                    id=f"m_kr_{i:03d}_1",
                    conversation_id=cid,
                    role="user",
                    content=f"第{i}条退款进度什么时候到账？",
                    turn=1,
                    redacted_at=now,
                )
            )
            db.add(
                Message(
                    id=f"m_kr_{i:03d}_2",
                    conversation_id=cid,
                    role="assistant",
                    content="您的退款正在财务审核中，请耐心等待。",
                    turn=2,
                    redacted_at=now,
                )
            )

        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name="kill 续跑验证",
                config={"prompt_version": "v0.3", "concurrency": 2, "max_stage": "label"},
                status="pending",
                stage_current="redact",
                cost_estimated=0.1,
                cost_spent=0.0,
                budget_cap=10.0,
            )
        )
        db.flush()
        for s_def in PIPELINE_STAGES:
            db.add(
                JobStage(
                    id=f"js_{uuid.uuid4().hex[:12]}",
                    job_id=job_id,
                    stage_key=s_def.key,
                    status="pending",
                    total=60 if s_def.key in ("redact", "label") else 0,
                    done=0,
                    failed=0,
                    cost_spent=0.0,
                    attempts=0,
                )
            )
        db.commit()
    eng.dispose()

    worker_py = tmp_path / "run_worker.py"
    worker_py.write_text(_WORKER_SCRIPT, encoding="utf-8")
    api_root = Path(__file__).resolve().parents[2]

    # 第 1 次启动：跑到 >= 10 条时强杀进程
    proc1 = subprocess.Popen(
        [sys.executable, str(worker_py), db_url, job_id, str(cache_file)],
        cwd=str(api_root),
    )
    done_before_kill = 0
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            with sqlite3.connect(db_file, timeout=5.0) as conn:
                done_before_kill = conn.execute(
                    "SELECT COUNT(*) FROM label_tasks WHERE job_id=? AND status='succeeded'",
                    (job_id,),
                ).fetchone()[0]
            if done_before_kill >= 10:
                break
            time.sleep(0.05)
    finally:
        proc1.kill()
        proc1.wait(timeout=10)

    with sqlite3.connect(db_file, timeout=5.0) as conn:
        succeeded_before_kill = [
            row[0]
            for row in conn.execute(
                "SELECT id FROM label_tasks WHERE job_id=? AND status='succeeded'",
                (job_id,),
            ).fetchall()
        ]
    assert 10 <= len(succeeded_before_kill) < 60, (
        f"强杀前完成数异常: {len(succeeded_before_kill)}"
    )

    # 第 2 次启动：从断点续跑直至完成
    proc2 = subprocess.run(
        [sys.executable, str(worker_py), db_url, job_id, str(cache_file)],
        cwd=str(api_root),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc2.returncode == 0, proc2.stderr

    with sqlite3.connect(db_file, timeout=5.0) as conn:
        job_row = conn.execute(
            "SELECT status, cost_spent FROM jobs WHERE id=?",
            (job_id,),
        ).fetchone()
        job_status, job_cost_spent = job_row[0], float(job_row[1])
        labels_cnt = conn.execute(
            "SELECT COUNT(*) FROM labels WHERE job_id=?",
            (job_id,),
        ).fetchone()[0]
        tasks_ok = conn.execute(
            "SELECT COUNT(*) FROM label_tasks WHERE job_id=? AND status='succeeded'",
            (job_id,),
        ).fetchone()[0]
        sum_task_cost = float(
            conn.execute(
                "SELECT COALESCE(SUM(cost), 0.0) FROM label_tasks WHERE job_id=?",
                (job_id,),
            ).fetchone()[0]
        )
        max_attempts = conn.execute(
            "SELECT MAX(attempts) FROM label_tasks WHERE job_id=?",
            (job_id,),
        ).fetchone()[0]
        attempts_2_cnt = conn.execute(
            "SELECT COUNT(*) FROM label_tasks WHERE job_id=? AND attempts = 2",
            (job_id,),
        ).fetchone()[0]
        placeholders = ",".join("?" for _ in succeeded_before_kill)
        rerun_completed = conn.execute(
            f"SELECT COUNT(*) FROM label_tasks WHERE id IN ({placeholders}) AND attempts != 1",
            succeeded_before_kill,
        ).fetchone()[0]
        llm_calls_cnt = conn.execute(
            "SELECT COUNT(*) FROM llm_calls WHERE job_id=?",
            (job_id,),
        ).fetchone()[0]

    assert job_status == "succeeded"
    assert labels_cnt == 60
    assert tasks_ok == 60
    assert rerun_completed == 0, f"强杀前已完成的 unit 不应重跑，重跑数={rerun_completed}"
    assert max_attempts <= 2
    assert attempts_2_cnt <= 2
    assert abs(job_cost_spent - sum_task_cost) < 1e-6, (
        f"成本不一致：jobs.cost_spent={job_cost_spent} vs SUM(label_tasks.cost)={sum_task_cost}"
    )
    assert 60 <= llm_calls_cnt <= 60 + attempts_2_cnt, (
        f"LLM 调用数异常：llm_calls_cnt={llm_calls_cnt}, attempts_2_cnt={attempts_2_cnt}"
    )
