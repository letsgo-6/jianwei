"""UX/UI 审判报告 4 批次修复集成回归测试。

覆盖：
1. _run_score_stage 排除 is_outlier / is_other / excluded 噪声簇并统计长尾失败数；
2. local_fast 领域融合向量避免跨领域混簇 + seed_demo (v0.5) #1 机会卡领域 100% 自洽；
3. DELETE /api/jobs/{job_id}/clusters/overrides/{override_id} 撤销恢复、cluster_stats 同步、
   demo 只读 403 护栏与机会卡排除/合并联动；
4. /api/evals/runs、/api/evals/reports 与 /api/conversations/search 只读查询安全边界。
"""

import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

import app.models  # noqa: E402, F401
from app.analysis.embedding import (  # noqa: E402
    DeterministicNgramBackend,
    format_text_for_embedding,
)
from app.analysis.scoring import materialize_cluster_stats  # noqa: E402
from app.api.deps import get_db  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, create_db_engine  # noqa: E402
from app.jobs.runner import JobRunner  # noqa: E402
from app.jobs.stages import PIPELINE_STAGES  # noqa: E402
from app.llm.cache import LLMCache  # noqa: E402
from app.llm.gateway import LLMGateway  # noqa: E402
from app.llm.providers.mock import MockLLMProvider  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.analysis import Cluster, ClusterMember, Opportunity  # noqa: E402
from app.models.dataset import Conversation, Dataset, Message  # noqa: E402
from app.models.eval import EvalRun  # noqa: E402
from app.models.job import Job, JobStage, Label  # noqa: E402
from app.schemas.privacy import ModelPricing, ModelRoutingConfig  # noqa: E402
from scripts.seed_demo import DEMO_JOB_ID, seed_demo_data  # noqa: E402

_DEMO_PATH = _API_ROOT / "data" / "demo" / "demo_100.jsonl"


def _make_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str):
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
    return eng, sf, TestClient(app), data_dir


def test_domain_fused_embedding_separates_cross_domain_queries() -> None:
    """相同开场句式但不同 domain 的向量余弦相似度应远低于同域对话。"""
    backend = DeterministicNgramBackend()
    inv_a = format_text_for_embedding("你好，我要咨询开票相关问题", "发票税务")
    inv_b = format_text_for_embedding("你好，我要咨询专票抬头修改", "发票税务")
    ref_a = format_text_for_embedding("你好，我要咨询退款相关问题", "售后退款")
    vecs = backend.encode([inv_a, inv_b, ref_a])
    sim_same_domain = float(np.dot(vecs[0], vecs[1]))
    sim_cross_domain = float(np.dot(vecs[0], vecs[2]))
    assert sim_same_domain > sim_cross_domain + 0.35
    assert sim_cross_domain < 0.45


@pytest.mark.asyncio
async def test_score_stage_excludes_outlier_other_and_excluded_clusters(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """噪声桶（is_outlier）、低占比长尾簇（is_other）与已排除簇均不得进入 Top 机会排序。"""
    eng, sf, client, _data_dir = _make_test_env(tmp_path, monkeypatch, "score_filter")
    try:
        now = datetime.now(UTC)
        ds_id = "ds_noise_filter"
        job_id = f"job_{uuid.uuid4().hex[:8]}"
        l2_id = f"{job_id}_l2_000"
        c_normal = f"{job_id}_l1_normal"
        c_outlier = f"{job_id}_l1_outlier"
        c_other = f"{job_id}_l1_tiny"

        with sf() as db:
            db.add(
                Dataset(
                    id=ds_id,
                    name="noise_filter.jsonl",
                    source_format="jsonl",
                    file_path="mock://noise.jsonl",
                    file_size=1024,
                    row_total=210,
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
                    name="噪声桶排除测试",
                    status="pending",
                    stage_current="score",
                    cost_estimated=0.1,
                    cost_spent=0.0,
                    budget_cap=20.0,
                    config={
                        "prompt_version": "v0.5",
                        "max_stage": "score",
                        "outlier_cluster_ids": [c_outlier],
                        "clustering": {"tail_share_threshold": 0.01},
                    },
                    created_at=now,
                )
            )
            db.flush()
            for s in PIPELINE_STAGES:
                done = s.order < 6
                db.add(
                    JobStage(
                        id=f"js_{uuid.uuid4().hex[:10]}",
                        job_id=job_id,
                        stage_key=s.key,
                        status="succeeded" if done else "pending",
                        total=0,
                        done=0,
                        failed=0,
                        cost_spent=0.0,
                        attempts=1 if done else 0,
                    )
                )
            db.add(
                Cluster(
                    id=l2_id,
                    job_id=job_id,
                    level=2,
                    parent_id=None,
                    label="售后退款",
                    description="测试大类",
                )
            )
            db.flush()
            db.add_all(
                [
                    Cluster(
                        id=c_normal,
                        job_id=job_id,
                        level=1,
                        parent_id=l2_id,
                        label="退款进度查询",
                        description="正常高失败簇",
                    ),
                    Cluster(
                        id=c_outlier,
                        job_id=job_id,
                        level=1,
                        parent_id=None,
                        label="未归类长尾",
                        description="噪声桶",
                    ),
                    Cluster(
                        id=c_other,
                        job_id=job_id,
                        level=1,
                        parent_id=l2_id,
                        label="极小长尾簇",
                        description="占比 < 1% 折叠入其他",
                    ),
                ]
            )
            db.flush()

            labels_by_conv: dict[str, Label] = {}
            members_map: dict[str, list[str]] = {
                l2_id: [],
                c_normal: [],
                c_outlier: [],
                c_other: [],
            }
            for i in range(210):
                cid = f"c_nf_{i:03d}"
                if i < 160:
                    target, is_out, outcome = c_normal, False, ("失败" if i < 60 else "成功")
                elif i < 209:
                    target, is_out, outcome = c_outlier, True, "失败"
                else:
                    target, is_out, outcome = c_other, False, "失败"

                db.add(
                    Conversation(
                        id=cid,
                        dataset_id=ds_id,
                        source_id=f"src_nf_{i:03d}",
                        turn_count=2,
                        char_len=24,
                        truncated=False,
                        meta={},
                        created_at=now,
                    )
                )
                db.flush()
                lb = Label(
                    id=f"lb_{i:03d}",
                    job_id=job_id,
                    conversation_id=cid,
                    task_summary=f"退款问题 {i}",
                    domain="售后退款",
                    outcome=outcome,
                    failure_types=["F-OFF"] if outcome == "失败" else [],
                    signals=["用户重复提问"] if outcome == "失败" else [],
                    evidence=f"退款问题 {i}",
                    confidence=0.9,
                    evidence_valid=True,
                    prompt_version="v0.5@test",
                )
                db.add(lb)
                db.add(
                    ClusterMember(
                        id=f"cm_{i:03d}",
                        job_id=job_id,
                        cluster_id=target,
                        conversation_id=cid,
                        membership_prob=0.9,
                        is_outlier=is_out,
                    )
                )
                labels_by_conv[cid] = lb
                members_map[target].append(cid)
                if target != c_outlier:
                    members_map[l2_id].append(cid)

            db.flush()
            materialize_cluster_stats(
                db,
                job_id=job_id,
                cluster_member_ids=members_map,
                labels_by_conv=labels_by_conv,
            )

        def gw_factory(_db: Session, _job: Job) -> LLMGateway:
            return LLMGateway(
                provider=MockLLMProvider(),
                routing=ModelRoutingConfig(provider="mock", cheap="mock", strong="mock"),
                pricing={"mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0)},
                cache=LLMCache(None),
                session_factory=sf,
                retry_delays=(0.01,),
            )

        runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
        status = await runner.run_job(job_id)
        assert status == "succeeded"

        res = client.get(f"/api/jobs/{job_id}/opportunities")
        assert res.status_code == 200
        body = res.json()
        assert [it["cluster_id"] for it in body["items"]] == [c_normal]
        # 49 条噪声失败 + 1 条极小长尾失败 = 50 条未归类长尾失败
        assert body["unclassified_failed_count"] == 50
        assert body["unclassified_cluster_count"] == 2
    finally:
        eng.dispose()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_demo_v05_coherence_and_delete_override_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """demo 示例使用 v0.5 重建后 #1 非长尾且代表证据领域 100% 自洽；demo 禁止撤销 overlay。"""
    eng, sf, client, _data_dir = _make_test_env(tmp_path, monkeypatch, "demo_v05")
    try:
        summary = await seed_demo_data(sf, demo_path=_DEMO_PATH, reset=True)
        assert summary["status"] == "seeded"

        with sf() as db:
            job = db.get(Job, DEMO_JOB_ID)
            assert job is not None
            assert (job.config or {}).get("prompt_version") == "v0.5"
            opps = list(
                db.scalars(
                    select(Opportunity)
                    .where(Opportunity.job_id == DEMO_JOB_ID)
                    .order_by(Opportunity.rank.asc())
                ).all()
            )
            assert len(opps) >= 5
            assert "未归类长尾" not in opps[0].title
            for opp in opps:
                ev_ids = list(opp.evidence_conversation_ids or [])
                doms = {
                    lb.domain
                    for lb in db.scalars(
                        select(Label).where(
                            Label.job_id == DEMO_JOB_ID,
                            Label.conversation_id.in_(ev_ids),
                        )
                    ).all()
                }
                assert len(doms) == 1, f"机会卡 #{opp.rank} 出现跨领域证据混配: {doms}"

        del_res = client.delete(f"/api/jobs/{DEMO_JOB_ID}/clusters/overrides/cov_fake")
        assert del_res.status_code == 403
        assert del_res.json()["error"]["code"] == "E_DEMO_READONLY"
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_override_delete_revoke_and_opportunity_linkage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证排除/合并叠加层与机会列表联动，以及 DELETE 撤销后完整恢复。"""
    eng, sf, client, _data_dir = _make_test_env(tmp_path, monkeypatch, "ov_revoke")
    try:
        now = datetime.now(UTC)
        ds_id = "ds_rv"
        job_id = f"job_{uuid.uuid4().hex[:8]}"
        l2_id = f"{job_id}_l2"
        c_a = f"{job_id}_l1_a"
        c_b = f"{job_id}_l1_b"

        with sf() as db:
            db.add(
                Dataset(
                    id=ds_id,
                    name="rv.jsonl",
                    source_format="jsonl",
                    file_path="mock://rv.jsonl",
                    file_size=512,
                    row_total=20,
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
                    name="叠加层撤销联动测试",
                    status="succeeded",
                    stage_current="score",
                    cost_estimated=0.1,
                    cost_spent=0.1,
                    budget_cap=20.0,
                    config={"clustering": {"tail_share_threshold": 0.0}},
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                Cluster(id=l2_id, job_id=job_id, level=2, label="售后", description="大类")
            )
            db.flush()
            db.add_all(
                [
                    Cluster(id=c_a, job_id=job_id, level=1, parent_id=l2_id, label="簇A"),
                    Cluster(id=c_b, job_id=job_id, level=1, parent_id=l2_id, label="簇B"),
                ]
            )
            db.flush()
            labels_map: dict[str, Label] = {}
            members_map: dict[str, list[str]] = {l2_id: [], c_a: [], c_b: []}
            for i in range(20):
                cid = f"c_rv_{i:02d}"
                target = c_a if i < 10 else c_b
                db.add(
                    Conversation(
                        id=cid,
                        dataset_id=ds_id,
                        source_id=f"s_rv_{i:02d}",
                        turn_count=2,
                        char_len=20,
                        truncated=False,
                        meta={},
                        created_at=now,
                    )
                )
                db.flush()
                lb = Label(
                    id=f"lb_rv_{i:02d}",
                    job_id=job_id,
                    conversation_id=cid,
                    task_summary=f"测试诉求 {i}",
                    domain="售后退款",
                    outcome="失败",
                    failure_types=["F-OFF"],
                    signals=[],
                    evidence=f"测试诉求 {i}",
                    confidence=0.9,
                    evidence_valid=True,
                    prompt_version="v0.5",
                )
                db.add(lb)
                db.add(
                    ClusterMember(
                        id=f"cm_rv_{i:02d}",
                        job_id=job_id,
                        cluster_id=target,
                        conversation_id=cid,
                        membership_prob=0.95,
                        is_outlier=False,
                    )
                )
                labels_map[cid] = lb
                members_map[target].append(cid)
                members_map[l2_id].append(cid)
            db.flush()
            materialize_cluster_stats(
                db, job_id=job_id, cluster_member_ids=members_map, labels_by_conv=labels_map
            )
            db.add_all(
                [
                    Opportunity(
                        id="opp_rv_a",
                        job_id=job_id,
                        cluster_id=c_a,
                        title="优化簇A",
                        problem="问题A",
                        suggestion=["建议A"],
                        evidence_conversation_ids=["c_rv_00"],
                        components={
                            "share": 0.5,
                            "failure_rate": 1.0,
                            "value_weight": 3.0,
                            "dsat_coeff": 1.0,
                            "size": 10,
                        },
                        score=1.5,
                        rank=1,
                        status="pending",
                    ),
                    Opportunity(
                        id="opp_rv_b",
                        job_id=job_id,
                        cluster_id=c_b,
                        title="优化簇B",
                        problem="问题B",
                        suggestion=["建议B"],
                        evidence_conversation_ids=["c_rv_10"],
                        components={
                            "share": 0.5,
                            "failure_rate": 1.0,
                            "value_weight": 3.0,
                            "dsat_coeff": 1.0,
                            "size": 10,
                        },
                        score=1.5,
                        rank=2,
                        status="pending",
                    ),
                ]
            )
            db.commit()

        # 1. 排除 c_a 后，机会列表联动过滤掉 opp_rv_a
        post_ex = client.post(
            f"/api/jobs/{job_id}/clusters/overrides",
            json={"kind": "exclude", "source_cluster_id": c_a},
        )
        assert post_ex.status_code == 200
        ov_id = post_ex.json()["overrides"][-1]["id"]
        opps_after_ex = client.get(f"/api/jobs/{job_id}/opportunities").json()
        assert [it["id"] for it in opps_after_ex["items"]] == ["opp_rv_b"]
        assert opps_after_ex["excluded_filtered_count"] == 1

        # 2. 撤销 exclude 记录后，c_a 与 opp_rv_a 完整恢复
        del_ex = client.delete(f"/api/jobs/{job_id}/clusters/overrides/{ov_id}")
        assert del_ex.status_code == 200
        assert del_ex.json()["l1_count"] == 2
        opps_restored = client.get(f"/api/jobs/{job_id}/opportunities").json()
        assert {it["id"] for it in opps_restored["items"]} == {"opp_rv_a", "opp_rv_b"}
        assert opps_restored["excluded_filtered_count"] == 0

        # 3. 再次删除不存在的 override_id 返回 404
        del_404 = client.delete(f"/api/jobs/{job_id}/clusters/overrides/{ov_id}")
        assert del_404.status_code == 404
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_evals_readonly_endpoints_and_conversation_search(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 /api/evals/runs、/api/evals/reports 安全枚举与 /api/conversations/search。"""
    eng, sf, client, data_dir = _make_test_env(tmp_path, monkeypatch, "evals_ro")
    try:
        exports_dir = data_dir / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        # 合法报告文件
        (exports_dir / "eval_demo_gate.json").write_text(
            json.dumps(
                {
                    "evalset_name": "demo_gate_60",
                    "evalset": "demo_gate_60.jsonl",
                    "sample_size": 60,
                    "judge_model": "qwen-max",
                    "summaries": {
                        "qwen-flash": {
                            "model": "qwen-flash",
                            "overall": {"passed": 57, "total": 60, "rate": 0.95},
                            "gates": [{"gate": "整体>=85%", "actual": "95.0%", "ok": True}],
                            "badcases": [],
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        # 非法命名文件不得被枚举
        (exports_dir / "secret_notes.json").write_text("{}", encoding="utf-8")
        # 损坏 JSON 容错跳过
        (exports_dir / "eval_broken.json").write_text("{not-json", encoding="utf-8")

        now = datetime.now(UTC)
        with sf() as db:
            db.add(
                EvalRun(
                    id="er_test_1",
                    label_prompt_version="v0.5@abcd1234",
                    model="qwen-flash",
                    dataset_hash="hash_001",
                    domain_accuracy=0.98,
                    domain_f1={"售后退款": 1.0},
                    kappa=0.9596,
                    failure_recall={"F-TOOL": 1.0, "F-KNO": 1.0},
                    evidence_valid_rate=1.0,
                    sample_size=50,
                    created_at=now,
                )
            )
            db.add(
                Dataset(
                    id="ds_srch",
                    name="srch.jsonl",
                    source_format="jsonl",
                    file_path="mock://srch.jsonl",
                    file_size=100,
                    row_total=1,
                    row_skipped=0,
                    skip_reasons={},
                    mapping={},
                    sample_mode="full",
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                Conversation(
                    id="conv_srch_001",
                    dataset_id="ds_srch",
                    source_id="ticket_invoice_99",
                    turn_count=1,
                    char_len=12,
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                Message(
                    id="m_srch_001",
                    conversation_id="conv_srch_001",
                    role="user",
                    content="专票抬头修改一直失败",
                    turn=1,
                    redacted_at=now,
                )
            )
            db.commit()

        runs_res = client.get("/api/evals/runs")
        assert runs_res.status_code == 200
        assert len(runs_res.json()["items"]) == 1
        assert runs_res.json()["items"][0]["label_prompt_version"] == "v0.5@abcd1234"

        reports_res = client.get("/api/evals/reports")
        assert reports_res.status_code == 200
        report_items = reports_res.json()["items"]
        assert [r["filename"] for r in report_items] == ["eval_demo_gate.json"]
        assert report_items[0]["models"][0]["all_gates_passed"] is True

        srch_res = client.get("/api/conversations/search?q=ticket_invoice")
        assert srch_res.status_code == 200
        srch_items = srch_res.json()["items"]
        assert len(srch_items) == 1
        assert srch_items[0]["conversation_id"] == "conv_srch_001"
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_list_datasets_aggregates_committed_conversations_and_backfills_row_total(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未入库草稿返回 committed_conversations=0；row_total=0 但有已入库会话时自动回填。"""
    eng, sf, client, _data_dir = _make_test_env(tmp_path, monkeypatch, "ds_counts")
    try:
        now = datetime.now(UTC)
        with sf() as db:
            db.add_all(
                [
                    Dataset(
                        id="ds_draft",
                        name="draft.jsonl",
                        source_format="jsonl",
                        file_path="mock://draft.jsonl",
                        file_size=128,
                        row_total=5,
                        row_skipped=0,
                        skip_reasons={},
                        mapping={},
                        sample_mode="full",
                        created_at=now,
                    ),
                    Dataset(
                        id="ds_zero_total",
                        name="backfill.jsonl",
                        source_format="jsonl",
                        file_path="mock://backfill.jsonl",
                        file_size=256,
                        row_total=0,
                        row_skipped=0,
                        skip_reasons={},
                        mapping={},
                        sample_mode="full",
                        created_at=now,
                    ),
                ]
            )
            db.flush()
            for idx in range(3):
                db.add(
                    Conversation(
                        id=f"c_bf_{idx}",
                        dataset_id="ds_zero_total",
                        source_id=f"s_bf_{idx}",
                        turn_count=2,
                        char_len=20,
                        truncated=False,
                        meta={},
                        created_at=now,
                    )
                )
            db.commit()

        res = client.get("/api/datasets")
        assert res.status_code == 200
        by_id = {it["id"]: it for it in res.json()["items"]}
        assert by_id["ds_draft"]["committed_conversations"] == 0
        assert by_id["ds_draft"]["row_total"] == 5
        assert by_id["ds_zero_total"]["committed_conversations"] == 3
        assert by_id["ds_zero_total"]["row_total"] == 3
    finally:
        eng.dispose()
        get_settings.cache_clear()
