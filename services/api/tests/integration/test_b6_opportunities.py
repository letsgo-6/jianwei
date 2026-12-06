"""B6 机会排序、需求卡片批量生成、采纳/忽略决策与 Markdown 导出集成测试。"""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.api.deps import get_db
from app.core.config import get_settings
from app.core.db import Base, create_db_engine
from app.jobs.runner import JobRunner
from app.jobs.service import create_and_start_job
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.main import create_app
from app.models.analysis import Opportunity
from app.models.dataset import Conversation, Dataset, Message
from app.models.job import Job, JobStage
from app.privacy.settings_service import update_app_settings
from app.schemas.jobs import JobCreateRequest
from app.schemas.privacy import (
    AppSettingsPayload,
    ClusteringConfig,
    ModelPricing,
    ModelRoutingConfig,
    ScoringProfile,
    ScoringSettings,
)


def _setup_b6_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str):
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


def _seed_b6_dataset(sf: sessionmaker[Session], *, ds_id: str) -> None:
    now = datetime.now(UTC)
    prompts = [
        ("我要申请订单退款，等了三天还没到账太差了", "抱歉让您久等，退款通常 1–3 个工作日到账。"),
        (
            "优惠券下单失败一直报错怎么回事，系统太卡了吧",
            "很抱歉系统异常，建议稍后重试或提供截图核查。",
        ),
        (
            "为什么电子发票一直开不出来，转人工客服！",
            "抱歉未能自动开票，请提供订单号为您手工补开。",
        ),
    ]
    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="B6 机会排序测试集",
                source_format="jsonl",
                file_path="mock://b6.jsonl",
                file_size=4096,
                row_total=30,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
                created_at=now,
            )
        )
        db.flush()
        for i in range(30):
            cid = f"c_{ds_id}_{i}"
            u_text, a_text = prompts[i % len(prompts)]
            db.add(
                Conversation(
                    id=cid,
                    dataset_id=ds_id,
                    source_id=f"src_b6_{i:03d}",
                    turn_count=2,
                    char_len=len(u_text) + len(a_text),
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                Message(
                    id=f"m_{ds_id}_{i}_1",
                    conversation_id=cid,
                    role="user",
                    content=f"{u_text}（编号 {i}）",
                    turn=1,
                    redacted_at=now,
                )
            )
            db.add(
                Message(
                    id=f"m_{ds_id}_{i}_2",
                    conversation_id=cid,
                    role="assistant",
                    content=a_text,
                    turn=2,
                    redacted_at=now,
                )
            )
        db.commit()


@pytest.mark.asyncio
async def test_b6_score_stage_ranking_decisions_and_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng, sf, client = _setup_b6_env(tmp_path, monkeypatch, "b6_flow")
    try:
        ds_id = f"ds_{uuid.uuid4().hex[:8]}"
        _seed_b6_dataset(sf, ds_id=ds_id)

        with sf() as db:
            update_app_settings(
                db,
                AppSettingsPayload(
                    redaction_rules=[],
                    model_routing=ModelRoutingConfig(
                        provider="mock",
                        cheap="mock",
                        strong="mock",
                        judge="mock",
                    ),
                    pricing={"mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0)},
                    default_budget_cap=60.0,
                    clustering=ClusteringConfig(
                        embedding_provider="local_fast",
                        min_cluster_size_floor=3,
                        min_samples=2,
                        tail_share_threshold=0.0,
                        max_named_clusters=20,
                    ),
                    scoring=ScoringSettings(
                        active_profile="均衡",
                        profiles=[
                            ScoringProfile(name="均衡", w1=1.0, w2=1.0, w3=1.0, w4=1.0),
                        ],
                        category_value_weights={"售后退款": 4.5, "发票税务": 3.5},
                    ),
                ),
            )
            created = await create_and_start_job(
                db,
                JobCreateRequest(
                    dataset_id=ds_id,
                    name="B6 全流程排序测试",
                    prompt_version="v0.1",
                    budget_cap=60.0,
                    max_stage="score",
                ),
            )
            job_id = created.job_id

        def gw_factory(_db: Session, _job: Job) -> LLMGateway:
            return LLMGateway(
                provider=MockLLMProvider(),
                routing=ModelRoutingConfig(provider="mock", cheap="mock", strong="mock"),
                pricing={"mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0)},
                cache=LLMCache(None),
                session_factory=sf,
                retry_delays=(0.01, 0.02),
            )

        runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
        await runner.run_job(job_id)

        with sf() as db:
            job_row = db.get(Job, job_id)
            assert job_row is not None
            assert job_row.status == "succeeded"

            stages = db.scalars(
                select(JobStage).where(JobStage.job_id == job_id)
            ).all()
            stage_map = {s.stage_key: s.status for s in stages}
            assert stage_map["score"] == "succeeded"
            assert stage_map["evalgen"] == "skipped"

            opps_in_db = db.scalars(
                select(Opportunity).where(Opportunity.job_id == job_id)
            ).all()
            assert len(opps_in_db) >= 1

        # 1. GET /api/jobs/{job_id}/opportunities 校验列表、分项与北极星统计
        list_res = client.get(f"/api/jobs/{job_id}/opportunities")
        assert list_res.status_code == 200
        body = list_res.json()
        assert body["total"] >= 1
        assert body["pending_count"] == body["total"]
        assert body["adopted_count"] == 0
        assert body["north_star_adoption_rate"] == 0.0
        first_opp = body["items"][0]
        assert first_opp["rank"] == 1
        assert first_opp["title"]
        assert first_opp["problem"]
        assert 1 <= len(first_opp["suggestions"]) <= 3
        comp = first_opp["components"]
        assert comp["share"] > 0
        assert comp["failure_rate"] > 0
        assert comp["value_weight"] >= 1.0
        assert comp["dsat_coeff"] >= 1.0
        assert len(first_opp["evidence_conversations"]) >= 1

        # 2. 自定义权重参数重排校验
        reweighted = client.get(f"/api/jobs/{job_id}/opportunities?w1=1.5&w2=1.2&w3=0.8&w4=1.3")
        assert reweighted.status_code == 200
        rw_body = reweighted.json()
        assert rw_body["weights"] == {"w1": 1.5, "w2": 1.2, "w3": 0.8, "w4": 1.3}

        # 3. 单个与批量 Markdown 导出格式校验（必须含 **建议 · 需人工判断**：）
        single_md = client.get(f"/api/opportunities/{first_opp['id']}/export")
        assert single_md.status_code == 200
        assert "text/markdown" in single_md.headers["content-type"]
        assert "**建议 · 需人工判断**：" in single_md.text
        assert "| 指标 | 数值 | 口径说明 |" in single_md.text
        assert "/conversations/" in single_md.text

        batch_md = client.get(f"/api/jobs/{job_id}/opportunities/export")
        assert batch_md.status_code == 200
        assert "**建议 · 需人工判断**：" in batch_md.text
        assert "# 改进机会清单 ·" in batch_md.text

        # 4. 忽略无原因必须拒绝（400 E_IGNORE_REASON_REQUIRED）
        bad_ignore = client.patch(
            f"/api/opportunities/{first_opp['id']}",
            json={"status": "ignored", "ignore_reason": "   "},
        )
        assert bad_ignore.status_code == 400
        assert bad_ignore.json()["error"]["code"] == "E_IGNORE_REASON_REQUIRED"

        # 5. 采纳第一张卡片
        adopt_res = client.patch(
            f"/api/opportunities/{first_opp['id']}",
            json={"status": "adopted"},
        )
        assert adopt_res.status_code == 200
        adopt_body = adopt_res.json()
        assert adopt_body["opportunity"]["status"] == "adopted"
        assert adopt_body["adopted_count"] == 1
        assert adopt_body["north_star_adoption_rate"] > 0.0

        # 6. 忽略一张卡片（带原因）：排序自动降到未忽略卡片之后，card_md 更新
        target_id = body["items"][1]["id"] if len(body["items"]) > 1 else first_opp["id"]
        ignore_res = client.patch(
            f"/api/opportunities/{target_id}",
            json={"status": "ignored", "ignore_reason": "排期延后至下季度"},
        )
        assert ignore_res.status_code == 200
        ignore_body = ignore_res.json()
        assert ignore_body["opportunity"]["status"] == "ignored"
        assert ignore_body["opportunity"]["ignore_reason"] == "排期延后至下季度"
        assert "排期延后至下季度" in ignore_body["opportunity"]["card_md"]

        if len(body["items"]) > 1:
            after_list = client.get(f"/api/jobs/{job_id}/opportunities").json()["items"]
            ignored_item = next(x for x in after_list if x["id"] == target_id)
            assert ignored_item["rank"] == len(after_list)
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_b6_settings_scoring_profiles_and_weights(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng, _sf, client = _setup_b6_env(tmp_path, monkeypatch, "b6_settings")
    try:
        res = client.get("/api/settings")
        assert res.status_code == 200
        payload = res.json()
        assert payload["scoring"]["active_profile"] == "均衡"
        assert len(payload["scoring"]["profiles"]) >= 4
        assert "售后退款" in payload["scoring"]["category_value_weights"]

        payload["scoring"]["active_profile"] = "团队自定义"
        payload["scoring"]["profiles"].append(
            {"name": "团队自定义", "w1": 1.2, "w2": 1.5, "w3": 1.0, "w4": 1.4}
        )
        payload["scoring"]["category_value_weights"]["支付结算"] = 5.0

        put_res = client.put("/api/settings", json=payload)
        assert put_res.status_code == 200
        updated = put_res.json()
        assert updated["scoring"]["active_profile"] == "团队自定义"
        assert updated["scoring"]["category_value_weights"]["支付结算"] == 5.0

        check_res = client.get("/api/settings").json()
        assert check_res["scoring"]["active_profile"] == "团队自定义"
        assert check_res["scoring"]["category_value_weights"]["支付结算"] == 5.0
    finally:
        eng.dispose()
        get_settings.cache_clear()
