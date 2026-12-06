"""B7 评测集生成、前序用户上下文截取、簇内 cosine>0.9 去重、人工审核与 JSONL/promptfoo 导出测试。"""

import json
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
from app.models.analysis import Cluster, ClusterMember, ClusterStat, Opportunity
from app.models.dataset import Conversation, Dataset, Message
from app.models.eval import EvalCase
from app.models.job import Job, JobStage, Label
from app.privacy.settings_service import update_app_settings
from app.schemas.jobs import JobCreateRequest
from app.schemas.privacy import (
    AppSettingsPayload,
    ClusteringConfig,
    ModelPricing,
    ModelRoutingConfig,
)


def _setup_b7_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str):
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


def _seed_multiturn_b7_dataset(sf: sessionmaker[Session], *, ds_id: str) -> None:
    """构造 24 条会话（含 5 轮多轮对话 + 同簇近似问法以验证去重与上下文截断）。"""
    now = datetime.now(UTC)
    prompts = [
        (
            "为什么我的退款等了三天还没到账，一直显示正在处理中太差了",
            "抱歉让您久等，正在处理中请耐心等待。",
        ),
        ("优惠券下单失败接口一直报错怎么回事", "系统报错请稍后再试。"),
        ("电子发票为什么开不出来，查不到记录", "接口超时，无法给具体时间。"),
    ]
    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="B7 多轮失败评测测试集",
                source_format="jsonl",
                file_path="mock://b7.jsonl",
                file_size=4096,
                row_total=24,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
                created_at=now,
            )
        )
        db.flush()
        for i in range(24):
            cid = f"c_{ds_id}_{i}"
            u_text, a_text = prompts[i % len(prompts)]
            if i == 0:
                # 第 0 条：构造 5 轮用户前序提问 + 助手回复，用于验证仅保留证据前最多 3 轮用户消息
                turns = [
                    ("user", "你好，我想查一笔订单"),
                    ("assistant", "您好，请提供订单号"),
                    ("user", "订单号是 ORD20250901"),
                    ("assistant", "收到，请问要查哪方面"),
                    ("user", "下单时间是昨天晚上"),
                    ("assistant", "好的已记录时间"),
                    ("user", "我是 VIP 会员加急单"),
                    ("assistant", "收到您的会员状态"),
                    ("user", "为什么我的退款等了三天还没到账，一直显示正在处理中太差了"),
                    ("assistant", "抱歉让您久等，正在处理中请耐心等待。"),
                ]
            else:
                turns = [
                    ("user", u_text),
                    ("assistant", a_text),
                ]
            db.add(
                Conversation(
                    id=cid,
                    dataset_id=ds_id,
                    source_id=f"src_b7_{i:03d}",
                    turn_count=len(turns),
                    char_len=sum(len(t[1]) for t in turns),
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
            db.flush()
            for t_idx, (role, content) in enumerate(turns, start=1):
                db.add(
                    Message(
                        id=f"m_{ds_id}_{i}_{t_idx}",
                        conversation_id=cid,
                        role=role,
                        content=content,
                        turn=t_idx,
                        redacted_at=now,
                    )
                )
        db.commit()


@pytest.mark.asyncio
async def test_b7_full_evalgen_pipeline_review_and_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng, sf, client = _setup_b7_env(tmp_path, monkeypatch, "b7_pipeline")
    try:
        ds_id = f"ds_{uuid.uuid4().hex[:8]}"
        _seed_multiturn_b7_dataset(sf, ds_id=ds_id)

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
                ),
            )
            created = await create_and_start_job(
                db,
                JobCreateRequest(
                    dataset_id=ds_id,
                    name="B7 全流程评测生成",
                    prompt_version="v0.1",
                    budget_cap=60.0,
                    max_stage="evalgen",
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

            evalgen_stage = db.scalar(
                select(JobStage).where(
                    JobStage.job_id == job_id, JobStage.stage_key == "evalgen"
                )
            )
            assert evalgen_stage is not None
            assert evalgen_stage.status == "succeeded"

            all_evals = list(
                db.scalars(select(EvalCase).where(EvalCase.job_id == job_id)).all()
            )
            assert len(all_evals) >= 1

        # 1. GET /api/jobs/{job_id}/evalcases 验证去重保留主用例 + 多轮仅取≤3轮用户上下文
        list_res = client.get(f"/api/jobs/{job_id}/evalcases")
        assert list_res.status_code == 200
        body = list_res.json()
        stats = body["stats"]
        assert stats["total_primary"] >= 1
        # 同簇内重复文案（每个失败簇有8条相同问法）应被余弦>0.9 去重折叠
        assert stats["dedup_folded_count"] >= 1
        assert body["items"][0]["rubric"]["must"]

        # 寻找多轮第 0 条用例（或确认含上下文条目仅含 user 角色且不超过 3 轮）
        all_res = client.get(f"/api/jobs/{job_id}/evalcases?include_duplicates=true").json()
        multi_turn_case = next(
            (x for x in all_res["items"] if x["source_id"] == "src_b7_000"),
            None,
        )
        assert multi_turn_case is not None
        assert len(multi_turn_case["context"]) == 3
        assert all(c["role"] == "user" for c in multi_turn_case["context"])
        assert [c["content"] for c in multi_turn_case["context"]] == [
            "订单号是 ORD20250901",
            "下单时间是昨天晚上",
            "我是 VIP 会员加急单",
        ]

        # 2. 审核工作流：空原因驳回 400 E_REJECT_REASON_REQUIRED
        c0 = body["items"][0]
        bad_reject = client.patch(
            f"/api/evalcases/{c0['id']}",
            json={"status": "rejected", "reject_reason": "   "},
        )
        assert bad_reject.status_code == 400
        assert bad_reject.json()["error"]["code"] == "E_REJECT_REASON_REQUIRED"

        # 3. 编辑 Rubric 并确认 -> edited=True，approval_rate 更新
        confirm_res = client.patch(
            f"/api/evalcases/{c0['id']}",
            json={
                "status": "confirmed",
                "rubric": {
                    "must": ["直接给出具体退款到账时间窗", "关联订单当前真实进度"],
                    "must_not": ["只回复正在处理中"],
                },
                "review_ms": 1800,
            },
        )
        assert confirm_res.status_code == 200
        c0_updated = confirm_res.json()["case"]
        assert c0_updated["status"] == "confirmed"
        assert c0_updated["edited"] is True
        assert c0_updated["review_ms"] == 1800
        assert confirm_res.json()["stats"]["confirmed_count"] == 1
        assert confirm_res.json()["stats"]["approval_rate"] == 1.0

        # 4. 合法驳回另一条（若存在）后校验 approval_rate 与 reject_reason
        if len(body["items"]) > 1:
            c1 = body["items"][1]
            rej_res = client.patch(
                f"/api/evalcases/{c1['id']}",
                json={
                    "status": "rejected",
                    "reject_reason": "问题过于宽泛，缺乏可测焦点",
                    "review_ms": 1200,
                },
            )
            assert rej_res.status_code == 200
            assert rej_res.json()["case"]["reject_reason"] == "问题过于宽泛，缺乏可测焦点"
            assert rej_res.json()["stats"]["rejected_count"] == 1
            assert rej_res.json()["stats"]["approval_rate"] == 0.5
            assert rej_res.json()["stats"]["avg_review_ms"] == 1500

            # 撤销为 draft 清空 reject_reason
            undo_res = client.patch(
                f"/api/evalcases/{c1['id']}",
                json={"status": "draft", "reject_reason": None},
            )
            assert undo_res.status_code == 200
            assert undo_res.json()["case"]["status"] == "draft"
            assert undo_res.json()["case"]["reject_reason"] is None

        # 5. JSONL 与 promptfoo.yaml 导出校验（对齐 PRD 附录 C 7 字段）
        jsonl_res = client.get(f"/api/jobs/{job_id}/evalcases/export?status=confirmed")
        assert jsonl_res.status_code == 200
        lines = [ln for ln in jsonl_res.text.strip().splitlines() if ln.strip()]
        assert len(lines) == 1
        exported_row = json.loads(lines[0])
        assert set(exported_row.keys()) == {
            "id",
            "input",
            "context",
            "rubric",
            "source_conversation_id",
            "failure_type",
            "cluster",
        }
        assert exported_row["source_conversation_id"] == c0["source_conversation_id"]
        assert "必须做到：" in exported_row["rubric"]

        pf_res = client.get(
            f"/api/jobs/{job_id}/evalcases/export?format=promptfoo&status=confirmed"
        )
        assert pf_res.status_code == 200
        assert f"file://evalcases_{job_id}_confirmed.jsonl" in pf_res.text
        assert "llm-rubric" in pf_res.text

        # 6. GET /api/evalsets 全局资产汇总列表
        evalsets_res = client.get("/api/evalsets")
        assert evalsets_res.status_code == 200
        summaries = evalsets_res.json()["items"]
        assert len(summaries) == 1
        assert summaries[0]["job_id"] == job_id
        assert summaries[0]["confirmed_count"] == 1
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_b7_intra_cluster_dedup_does_not_merge_across_clusters_and_ondemand_generate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证去重严格限于簇内（不同簇的相同提问不被误合并），及按机会卡/簇按需触发生成。"""
    eng, sf, client = _setup_b7_env(tmp_path, monkeypatch, "b7_dedup")
    now = datetime.now(UTC)
    try:
        ds_id = "ds_cross_cluster"
        job_id = "job_cross_cluster"
        with sf() as db:
            db.add(
                Dataset(
                    id=ds_id,
                    name="跨簇去重边界集",
                    source_format="jsonl",
                    file_path="mock://cross.jsonl",
                    file_size=512,
                    row_total=3,
                    row_skipped=0,
                    skip_reasons={},
                    mapping={},
                    sample_mode="full",
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                Job(
                    id=job_id,
                    dataset_id=ds_id,
                    name="跨簇去重测试",
                    status="succeeded",
                    stage_current="score",
                    budget_cap=60.0,
                    cost_spent=0.0,
                    config={"provider": "mock", "prompt_version": "v0.1"},
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                JobStage(
                    id="js_eval_cross",
                    job_id=job_id,
                    stage_key="evalgen",
                    status="pending",
                )
            )
            db.add_all(
                [
                    Cluster(
                        id="cl_a",
                        job_id=job_id,
                        level=1,
                        label="退款未到账",
                        description="退款场景",
                    ),
                    Cluster(
                        id="cl_b",
                        job_id=job_id,
                        level=1,
                        label="保证金退还",
                        description="保证金场景",
                    ),
                ]
            )
            db.flush()
            db.add_all(
                [
                    ClusterStat(
                        id="cs_a",
                        job_id=job_id,
                        cluster_id="cl_a",
                        size=2,
                        share=0.67,
                        failure_rate=1.0,
                        value_weight=4.0,
                    ),
                    ClusterStat(
                        id="cs_b",
                        job_id=job_id,
                        cluster_id="cl_b",
                        size=1,
                        share=0.33,
                        failure_rate=1.0,
                        value_weight=3.0,
                    ),
                ]
            )
            same_question = "为什么退款过了五天还是显示处理中，到底什么时候到账"
            convs = [
                ("cv_a1", "cl_a", 0.95),
                ("cv_a2", "cl_a", 0.65),
                ("cv_b1", "cl_b", 0.80),
            ]
            for cid, cl_id, conf in convs:
                db.add(
                    Conversation(
                        id=cid,
                        dataset_id=ds_id,
                        source_id=f"src_{cid}",
                        turn_count=2,
                        char_len=40,
                        truncated=False,
                        meta={},
                        created_at=now,
                    )
                )
                db.flush()
                db.add_all(
                    [
                        Message(
                            id=f"m_{cid}_1",
                            conversation_id=cid,
                            role="user",
                            content=same_question,
                            turn=1,
                            redacted_at=now,
                        ),
                        Message(
                            id=f"m_{cid}_2",
                            conversation_id=cid,
                            role="assistant",
                            content="请耐心等待",
                            turn=2,
                            redacted_at=now,
                        ),
                    ]
                )
                db.add(
                    Label(
                        id=f"lb_{cid}",
                        job_id=job_id,
                        conversation_id=cid,
                        task_summary="退款时间咨询",
                        domain="售后退款",
                        outcome="失败",
                        failure_types=["F-OFF"],
                        signals=["用户重复提问"],
                        evidence="请耐心等待",
                        evidence_message_id=f"m_{cid}_2",
                        evidence_start=0,
                        evidence_end=5,
                        confidence=conf,
                        evidence_valid=True,
                        prompt_version="v0.1",
                    )
                )
                db.add(
                    ClusterMember(
                        id=f"cm_{cid}",
                        job_id=job_id,
                        cluster_id=cl_id,
                        conversation_id=cid,
                    )
                )
            db.add(
                Opportunity(
                    id="opp_cross_a",
                    job_id=job_id,
                    cluster_id="cl_a",
                    title="优化退款时效说明",
                    problem="退款等待长",
                    suggestion=["给出精确时间窗"],
                    evidence_conversation_ids=["cv_a1"],
                    components={
                        "share": 0.67,
                        "failure_rate": 1.0,
                        "value_weight": 4.0,
                        "dsat_coeff": 1.0,
                    },
                    score=2.68,
                    rank=1,
                    status="adopted",
                    card_md="",
                )
            )
            db.commit()

        # 仅按 cl_a 机会卡生成：cl_a 内两条同文案应折叠为 1 条主用例（保留 0.95）+ 1 条折叠
        res_a = client.post(
            f"/api/jobs/{job_id}/evalcases/generate",
            json={"opportunity_id": "opp_cross_a"},
        )
        assert res_a.status_code == 200
        gen_a = res_a.json()
        assert gen_a["created_count"] == 1
        assert gen_a["dedup_folded_count"] == 1

        list_a = client.get(f"/api/jobs/{job_id}/evalcases").json()
        assert list_a["items"][0]["source_conversation_id"] == "cv_a1"
        assert list_a["items"][0]["duplicate_count"] == 1
        assert list_a["items"][0]["duplicates"][0]["source_conversation_id"] == "cv_a2"

        # 再触发 cl_b：即便文案完全一致，因为跨簇，不能合并进 cl_a，应再新增 1 条主用例
        res_b = client.post(
            f"/api/jobs/{job_id}/evalcases/generate",
            json={"cluster_ids": ["cl_b"]},
        )
        assert res_b.status_code == 200
        assert res_b.json()["created_count"] == 1
        assert res_b.json()["total_primary"] == 2
    finally:
        eng.dispose()
        get_settings.cache_clear()
