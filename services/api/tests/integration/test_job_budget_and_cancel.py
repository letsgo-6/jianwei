"""预算守卫、取消、单条 invalid 不阻塞整体、成本预估偏差与 SSE 流测试。"""

import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.jobs.runner import JobRunner
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.interfaces import LLMMessage, ProviderResponse, TokenUsage
from app.llm.providers.mock import MockLLMProvider
from app.main import create_app
from app.models.dataset import Conversation, Dataset, Message
from app.models.job import Job, JobStage, LabelTask
from app.schemas.jobs import JobEstimateRequest
from app.schemas.privacy import ModelPricing, ModelRoutingConfig


class _FlakyInvalidProvider:
    """让第 1 条对话永远返回非法 JSON（验证 invalid 不阻塞其余会话）。"""

    async def generate(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.0,
        response_mode: Literal["json_schema", "json_object", "text"] = "text",
        json_schema: dict[str, Any] | None = None,
    ) -> ProviderResponse:
        user_msg = "\n".join(m.content for m in messages if m.role == "user")
        if "BAD_ROW_TOKEN" in user_msg:
            return ProviderResponse(
                text="broken non json output",
                usage=TokenUsage(tokens_in=100, tokens_out=30),
                model=model,
            )
        return await MockLLMProvider().generate(
            model=model,
            messages=messages,
            temperature=temperature,
            response_mode=response_mode,
            json_schema=json_schema,
        )


def _seed_conversations(
    sf: sessionmaker[Session],
    *,
    ds_id: str,
    count: int,
    bad_index: int | None = None,
) -> None:
    now = datetime.now(UTC)
    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="test_ds.jsonl",
                source_format="jsonl",
                file_path="dummy.jsonl",
                file_size=1024,
                row_total=count,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        for i in range(count):
            cid = f"c_{ds_id}_{i:03d}"
            db.add(
                Conversation(
                    id=cid,
                    dataset_id=ds_id,
                    source_id=f"s_{i}",
                    turn_count=2,
                    char_len=45,
                    truncated=False,
                    meta={},
                )
            )
            db.flush()
            u_text = (
                "BAD_ROW_TOKEN 请帮我查一下退款"
                if i == bad_index
                else f"第{i}条退款进度到哪一步了？"
            )
            db.add(
                Message(
                    id=f"m_{ds_id}_{i}_1",
                    conversation_id=cid,
                    role="user",
                    content=u_text,
                    turn=1,
                    redacted_at=now,
                )
            )
            db.add(
                Message(
                    id=f"m_{ds_id}_{i}_2",
                    conversation_id=cid,
                    role="assistant",
                    content="已为您核实，预计 1–3 个工作日内原路退回。",
                    turn=2,
                    redacted_at=now,
                )
            )
        db.commit()


@pytest.mark.asyncio
async def test_budget_pause_resume_and_estimate_accuracy(tmp_path: Path) -> None:
    db_file = tmp_path / "budget.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    _seed_conversations(sf, ds_id="ds_b", count=25)

    # 设定较高单价（每 1M in=¥1000, out=¥2000）使 25 条花费明显可测并触发预算暂停
    pricing = {"mock": ModelPricing(in_per_1m=1000.0, out_per_1m=2000.0)}

    def gw_factory(_db: Session, _job: Job) -> LLMGateway:
        return LLMGateway(
            provider=MockLLMProvider(),
            routing=ModelRoutingConfig(provider="mock", cheap="mock"),
            pricing=pricing,
            cache=LLMCache(None),
            session_factory=sf,
            retry_delays=(0.01, 0.02),
        )

    runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)

    # 验证成本预估偏差 ≤ 30%
    from app.jobs.service import estimate_job
    from app.privacy.settings_service import update_app_settings
    from app.schemas.privacy import AppSettingsPayload

    with sf() as db:
        update_app_settings(
            db,
            AppSettingsPayload(
                redaction_rules=[],
                model_routing=ModelRoutingConfig(provider="mock", cheap="mock"),
                pricing=pricing,
                default_budget_cap=60.0,
            ),
        )
        est = estimate_job(db, JobEstimateRequest(dataset_id="ds_b"))

    low_cap = round(est.cost * 0.35, 4)
    job_id = "job_budget"
    with sf() as db:
        db.add(
            Job(
                id=job_id,
                dataset_id="ds_b",
                name="预算暂停验证",
                config={"prompt_version": "v0.3", "concurrency": 1, "max_stage": "label"},
                status="pending",
                stage_current="redact",
                cost_estimated=est.cost,
                cost_spent=0.0,
                budget_cap=low_cap,
            )
        )
        db.commit()

    st1 = await runner.run_job(job_id)
    assert st1 == "paused_budget"

    # 调高预算并续跑完成
    with sf() as db:
        job = db.get(Job, job_id)
        assert job is not None
        job.budget_cap = est.cost * 2.0
        job.status = "pending"
        for js in db.scalars(select(JobStage).where(JobStage.job_id == job_id)).all():
            if js.status in ("paused", "running"):
                js.status = "pending"
        db.commit()

    st2 = await runner.run_job(job_id)
    assert st2 == "succeeded"

    with sf() as db:
        final_job = db.get(Job, job_id)
        assert final_job is not None
        actual_cost = final_job.cost_spent
        # 预估偏差 ≤ 30%（扣除固定项后比对）
        rel_err = abs(est.cost - actual_cost) / max(actual_cost, 1e-6)
        assert rel_err <= 0.30, f"预估 {est.cost} vs 实测 {actual_cost}, 偏差 {rel_err:.2%}"

    eng.dispose()


@pytest.mark.asyncio
async def test_invalid_unit_does_not_block_job(tmp_path: Path) -> None:
    db_file = tmp_path / "invalid_unit.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    _seed_conversations(sf, ds_id="ds_inv", count=10, bad_index=3)

    def gw_factory(_db: Session, _job: Job) -> LLMGateway:
        return LLMGateway(
            provider=_FlakyInvalidProvider(),
            routing=ModelRoutingConfig(provider="mock", cheap="mock"),
            cache=LLMCache(None),
            session_factory=sf,
            retry_delays=(0.01,),
        )

    runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
    job_id = f"job_{uuid.uuid4().hex[:8]}"
    with sf() as db:
        db.add(
            Job(
                id=job_id,
                dataset_id="ds_inv",
                name="单条 invalid 测试",
                config={"prompt_version": "v0.3", "concurrency": 4, "max_stage": "label"},
                status="pending",
                cost_estimated=0.01,
                cost_spent=0.0,
                budget_cap=10.0,
            )
        )
        db.commit()

    status = await runner.run_job(job_id)
    assert status == "succeeded"

    with sf() as db:
        tasks = list(db.scalars(select(LabelTask).where(LabelTask.job_id == job_id)).all())
        assert sum(1 for t in tasks if t.status == "invalid") == 1
        assert sum(1 for t in tasks if t.status == "succeeded") == 9
    eng.dispose()


def test_jobs_api_and_sse_stream(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'api_jobs.db').as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    _seed_conversations(sf, ds_id="ds_api", count=5)

    test_app = create_app(enable_runner=False)

    def override_db() -> Generator[Session, None, None]:
        db = sf()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_db] = override_db
    with TestClient(test_app) as client:
        est = client.post("/api/jobs/estimate", json={"dataset_id": "ds_api"})
        assert est.status_code == 200
        assert est.json()["conversation_count"] == 5

        cr = client.post("/api/jobs", json={"dataset_id": "ds_api", "name": "SSE测试任务"})
        assert cr.status_code == 201
        jid = cr.json()["job_id"]

        # 取消并校验 SSE 立即输出快照与 done
        can = client.post(f"/api/jobs/{jid}/cancel")
        assert can.status_code == 200
        assert can.json()["status"] == "canceled"

        sse = client.get(f"/api/jobs/{jid}/events")
        assert sse.status_code == 200
        assert "event: stage" in sse.text
        assert "event: cost" in sse.text
        assert "event: done" in sse.text

    eng.dispose()
    get_settings.cache_clear()
