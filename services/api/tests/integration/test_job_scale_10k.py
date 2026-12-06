"""1 万条会话端到端打标压测（Mock Provider，验证 ≤ 60 分钟上限及状态机一致性）。"""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, create_db_engine
from app.jobs.runner import JobRunner
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.models.dataset import Conversation, Dataset, Message
from app.models.job import Job, Label
from app.schemas.privacy import ModelRoutingConfig


@pytest.mark.asyncio
async def test_10k_conversations_labeling_scale(tmp_path: Path) -> None:
    db_file = tmp_path / "scale_10k.db"
    eng = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    now = datetime.now(UTC)
    ds_id = "ds_10k"
    job_id = f"job_{uuid.uuid4().hex[:10]}"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="scale_10k.jsonl",
                source_format="jsonl",
                file_path="scale.jsonl",
                file_size=1024,
                row_total=10_000,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        convs = []
        msgs = []
        for i in range(10_000):
            cid = f"c10k_{i:05d}"
            convs.append(
                {
                    "id": cid,
                    "dataset_id": ds_id,
                    "source_id": f"src_{i}",
                    "turn_count": 2,
                    "char_len": 40,
                    "truncated": False,
                    "meta": {},
                    "created_at": now,
                }
            )
            msgs.append(
                {
                    "id": f"m10k_{i:05d}_1",
                    "conversation_id": cid,
                    "role": "user",
                    "content": f"第 {i % 20} 类问题：退款进度什么时候到账？",
                    "turn": 1,
                    "redacted_at": now,
                    "created_at": now,
                }
            )
            msgs.append(
                {
                    "id": f"m10k_{i:05d}_2",
                    "conversation_id": cid,
                    "role": "assistant",
                    "content": "财务审核中，预计 1–3 个工作日到账。",
                    "turn": 2,
                    "redacted_at": now,
                    "created_at": now,
                }
            )
            if len(convs) >= 2000:
                db.execute(insert(Conversation), convs)
                db.execute(insert(Message), msgs)
                convs.clear()
                msgs.clear()
        if convs:
            db.execute(insert(Conversation), convs)
            db.execute(insert(Message), msgs)

        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name="1万条打标压测",
                config={"prompt_version": "v0.3", "concurrency": 32, "max_stage": "label"},
                status="pending",
                cost_estimated=5.0,
                cost_spent=0.0,
                budget_cap=100.0,
            )
        )
        db.commit()

    shared_cache = LLMCache(None)

    def gw_factory(_db: Session, _job: Job) -> LLMGateway:
        return LLMGateway(
            provider=MockLLMProvider(),
            routing=ModelRoutingConfig(provider="mock", cheap="mock", requests_per_minute=60000),
            cache=shared_cache,
            session_factory=None,
            retry_delays=(0.01,),
        )

    runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
    t0 = time.perf_counter()
    final_status = await runner.run_job(job_id)
    elapsed = time.perf_counter() - t0

    assert final_status == "succeeded"
    assert elapsed <= 300.0, f"1 万条压测耗时过长：{elapsed:.2f}s"

    with sf() as db:
        label_count = db.scalar(
            select(func.count()).select_from(Label).where(Label.job_id == job_id)
        )
        assert label_count == 10_000
    eng.dispose()
