"""阶段 4 审计优化专项回归测试：demo 只读、ReDoS、口径统一、CSV 磁盘归并、相对路径与孤儿恢复。"""

import csv
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import sessionmaker

from app.analysis.scoring import materialize_cluster_stats
from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.core.db import Base, create_db_engine
from app.ingest import mapping as mapping_mod
from app.ingest.mapping import IngestStats, iter_parsed_conversations
from app.ingest.reader import FileSourceAdapter
from app.jobs.overrides import apply_cluster_override
from app.jobs.runner import JobRunner
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.main import create_app
from app.models.analysis import Cluster, ClusterMember, Opportunity
from app.models.dataset import Conversation, Dataset, Message
from app.models.eval import EvalCase
from app.models.job import Job, JobStage, Label, LabelTask
from app.privacy.rules import validate_custom_regex
from app.schemas.clusters import ClusterOverrideCreateRequest
from app.schemas.datasets import MappingConfig
from app.schemas.privacy import ModelRoutingConfig


def test_demo_readonly_guardrails_block_all_mutations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 is_demo=True（job_id='demo'）在全部写接口返回 403 E_DEMO_READONLY。"""
    db_file = tmp_path / "demo_guard.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    now = datetime.now(UTC)

    with sf() as db:
        db.add(
            Dataset(
                id="ds_d",
                name="demo.jsonl",
                source_format="jsonl",
                file_path="d.jsonl",
                file_size=10,
                row_total=1,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        db.add(
            Conversation(
                id="c_d_1",
                dataset_id="ds_d",
                source_id="s1",
                turn_count=1,
                char_len=5,
                truncated=False,
                meta={},
                created_at=now,
            )
        )
        db.flush()
        db.add(
            Job(
                id="demo",
                dataset_id="ds_d",
                name="示例报告",
                config={},
                status="succeeded",
                is_demo=True,
                cost_estimated=0.0,
                cost_spent=0.0,
                budget_cap=10.0,
            )
        )
        db.flush()
        db.add(Cluster(id="cl_d_1", job_id="demo", level=1, label="测试簇", description=""))
        db.flush()
        db.add(
            Opportunity(
                id="opp_d_1",
                job_id="demo",
                cluster_id="cl_d_1",
                title="t",
                problem="p",
                suggestion=[],
                evidence_conversation_ids=[],
                components={},
                score=1.0,
                rank=1,
                status="pending",
                card_md="",
            )
        )
        db.add(
            EvalCase(
                id="ev_d_1",
                job_id="demo",
                source_conversation_id="c_d_1",
                cluster_id="cl_d_1",
                failure_type="F-OFF",
                input="q",
                input_hash="h1",
                context=[],
                rubric={"must": ["a"], "must_not": []},
                status="draft",
            )
        )
        db.commit()

    app = create_app(enable_runner=False)

    def override_db():
        with sf() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        for method, url, payload in (
            (
                "POST",
                "/api/jobs/demo/clusters/overrides",
                {"kind": "rename", "source_cluster_id": "cl_d_1", "payload": {"name": "hack"}},
            ),
            (
                "PATCH",
                "/api/opportunities/opp_d_1",
                {"status": "ignored", "ignore_reason": "hack"},
            ),
            (
                "PATCH",
                "/api/evalcases/ev_d_1",
                {"status": "rejected", "reject_reason": "hack"},
            ),
            ("POST", "/api/jobs/demo/evalcases/generate", {"max_cases": 10}),
            ("POST", "/api/jobs/demo/cancel", None),
            ("POST", "/api/jobs/demo/resume", {"budget_cap": 99.0}),
        ):
            res = client.request(method, url, json=payload)
            assert res.status_code == 403, f"{method} {url} 期望 403，实际 {res.status_code}"
            assert res.json()["error"]["code"] == "E_DEMO_READONLY"

    eng.dispose()
    get_settings.cache_clear()


def test_custom_regex_redos_blocked_quickly() -> None:
    """验证高危嵌套量词正则被静态 AST/超时机制毫秒级拦截，合法规则不受影响。"""
    for bad in (r"(a+)+$", r"([a-zA-Z0-9]+)*@example\.com", r"(a|aa)+$"):
        t0 = time.perf_counter()
        valid, _hits, _samples, err = validate_custom_regex(bad)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert valid is False
        assert err is not None
        assert elapsed_ms < 1000.0, f"ReDoS 检测过慢: {elapsed_ms:.1f}ms"

    ok, hits, _samples, err = validate_custom_regex(r"\bEMP\d{6}\b")
    assert ok is True and err is None and hits > 0


def test_overview_metrics_consistent_after_exclude_and_tabular_csv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 tabular CSV 会话总数口径以及 exclude 簇后 KPI 与有效簇树同步。"""
    db_file = tmp_path / "ov_sync.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    now = datetime.now(UTC)

    with sf() as db:
        # 模拟 tabular CSV：20 条会话，共 60 条消息行（row_total=60）
        db.add(
            Dataset(
                id="ds_csv",
                name="tab.csv",
                source_format="csv",
                file_path="tab.csv",
                file_size=1024,
                row_total=60,
                row_skipped=0,
                skip_reasons={},
                mapping={"mode": "tabular"},
                sample_mode="full",
            )
        )
        db.flush()
        db.add(
            Job(
                id="j_csv",
                dataset_id="ds_csv",
                name="CSV 口径校验",
                config={"clustering": {"tail_share_threshold": 0.0}},
                status="succeeded",
                stage_current="name",
                cost_estimated=0.0,
                cost_spent=0.0,
                budget_cap=10.0,
            )
        )
        db.flush()
        db.add(Cluster(id="l2_a", job_id="j_csv", level=2, label="大类A", description=""))
        db.flush()
        db.add_all(
            [
                Cluster(id="l1_keep", job_id="j_csv", level=1, parent_id="l2_a", label="保留"),
                Cluster(id="l1_drop", job_id="j_csv", level=1, parent_id="l2_a", label="排除"),
            ]
        )
        db.flush()
        labels_map = {}
        members_map: dict[str, list[str]] = {"l1_keep": [], "l1_drop": [], "l2_a": []}
        for i in range(20):
            cid = f"c_tab_{i:02d}"
            db.add(
                Conversation(
                    id=cid,
                    dataset_id="ds_csv",
                    source_id=cid,
                    turn_count=3,
                    char_len=20,
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
        db.flush()
        for i in range(20):
            cid = f"c_tab_{i:02d}"
            cl = "l1_keep" if i < 10 else "l1_drop"
            outcome = "成功" if i < 10 else "失败"
            lb = Label(
                id=f"lb_{i:02d}",
                job_id="j_csv",
                conversation_id=cid,
                task_summary=f"s{i}",
                domain="测试",
                outcome=outcome,
                failure_types=["F-OFF"] if outcome == "失败" else [],
                signals=["转人工"] if outcome == "失败" else [],
                evidence=f"s{i}",
                confidence=0.9,
                evidence_valid=True,
                prompt_version="v0.3",
            )
            db.add(lb)
            db.add(
                ClusterMember(
                    id=f"cm_{i:02d}",
                    job_id="j_csv",
                    cluster_id=cl,
                    conversation_id=cid,
                    membership_prob=1.0,
                    is_outlier=False,
                )
            )
            labels_map[cid] = lb
            members_map[cl].append(cid)
            members_map["l2_a"].append(cid)
        db.flush()
        materialize_cluster_stats(
            db, job_id="j_csv", cluster_member_ids=members_map, labels_by_conv=labels_map
        )

    app = create_app(enable_runner=False)

    def override_db():
        with sf() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        ov1 = client.get("/api/jobs/j_csv/overview").json()
        # CSV 真实会话数应为 20，而非 row_total=60
        assert ov1["totals"]["conversations"] == 20
        assert ov1["kpis"]["failure_rate"] == pytest.approx(0.5, abs=1e-4)

        # 排除全部失败的 l1_drop 后，KPI 应立即同步为 10 条 / 失败率 0.0 / 不满率 0.0
        with sf() as db:
            apply_cluster_override(
                db,
                "j_csv",
                ClusterOverrideCreateRequest(kind="exclude", source_cluster_id="l1_drop"),
            )
        ov2 = client.get("/api/jobs/j_csv/overview").json()
        assert ov2["kpis"]["total_conversations"] == 10
        assert ov2["kpis"]["success_rate"] == pytest.approx(1.0, abs=1e-4)
        assert ov2["kpis"]["failure_rate"] == pytest.approx(0.0, abs=1e-4)
        assert ov2["kpis"]["dsat_rate"] == pytest.approx(0.0, abs=1e-4)

    eng.dispose()
    get_settings.cache_clear()


def test_csv_disk_merge_matches_memory_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证乱序 CSV 磁盘临时表归并排序结果与内存路径完全一致（含坏行隔离与轮次排序）。"""
    csv_file = tmp_path / "shuffled.csv"
    with csv_file.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["conversation_id", "turn", "role", "content", "timestamp"])
        # 故意打乱会话与 turn 顺序并掺入空消息坏行
        rows = [
            ["conv_b", 2, "assistant", "B2", "2026-11-02T00:00:00Z"],
            ["conv_a", 3, "user", "A3", "2026-11-01T00:00:00Z"],
            ["bad_empty", 1, "user", "   ", "2026-11-03T00:00:00Z"],
            ["conv_a", 1, "user", "A1", "2026-11-01T00:00:00Z"],
            ["conv_b", 1, "user", "B1", "2026-11-02T00:00:00Z"],
            ["conv_a", 2, "assistant", "A2", "2026-11-01T00:00:00Z"],
        ]
        w.writerows(rows)

    cfg = MappingConfig(
        mode="tabular",
        conversation_id_field="conversation_id",
        role_field="role",
        content_field="content",
        timestamp_field="timestamp",
        turn_field="turn",
    )

    stats_mem = IngestStats()
    mem_convs = list(iter_parsed_conversations(FileSourceAdapter(csv_file, "csv"), cfg, stats_mem))

    monkeypatch.setattr(mapping_mod, "TABULAR_DISK_SPILL_BYTES", 10)
    stats_disk = IngestStats()
    disk_convs = list(
        iter_parsed_conversations(FileSourceAdapter(csv_file, "csv"), cfg, stats_disk)
    )

    assert stats_disk.row_total == stats_mem.row_total == 6
    assert stats_disk.row_skipped == stats_mem.row_skipped == 1
    assert [c.source_id for c in disk_convs] == [c.source_id for c in mem_convs] == [
        "conv_b",
        "conv_a",
    ]
    for dc, mc in zip(disk_convs, mem_convs, strict=True):
        assert [(m.turn, m.role, m.content) for m in dc.messages] == [
            (m.turn, m.role, m.content) for m in mc.messages
        ]


def test_relative_sqlite_url_anchored_to_project_root() -> None:
    """验证 sqlite:///./data/app.db 相对路径自动锚定至项目根目录。"""
    s = Settings(database_url="sqlite:///./data/app.db")
    assert s.resolved_database_url.startswith("sqlite:///")
    rel_part = s.resolved_database_url.removeprefix("sqlite:///")
    assert not rel_part.startswith("./")
    assert Path(rel_part).is_absolute()
    assert rel_part.endswith("/data/app.db")


@pytest.mark.asyncio
async def test_recover_heals_orphan_succeeded_label_tasks(tmp_path: Path) -> None:
    """验证孤儿 LabelTask(status='succeeded' 但缺失 labels 行) 在恢复时自动重置补标。"""
    db_file = tmp_path / "orphan.db"
    eng = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    now = datetime.now(UTC)

    with sf() as db:
        db.add(
            Dataset(
                id="ds_o",
                name="o.jsonl",
                source_format="jsonl",
                file_path="o.jsonl",
                file_size=1,
                row_total=3,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        for i in range(3):
            cid = f"co_{i}"
            db.add(
                Conversation(
                    id=cid,
                    dataset_id="ds_o",
                    source_id=cid,
                    turn_count=1,
                    char_len=10,
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
            db.flush()
            db.add(
                Message(
                    id=f"mo_{i}",
                    conversation_id=cid,
                    role="user",
                    content=f"退款何时到账 #{i}",
                    turn=1,
                    redacted_at=now,
                )
            )
        db.add(
            Job(
                id="j_orphan",
                dataset_id="ds_o",
                name="orphan",
                status="running",
                config={"prompt_version": "v0.3", "concurrency": 2, "max_stage": "label"},
                budget_cap=10.0,
            )
        )
        db.flush()
        db.add(
            JobStage(
                id="js_o_lbl",
                job_id="j_orphan",
                stage_key="label",
                status="running",
                total=3,
                done=3,
            )
        )
        db.execute(
            insert(LabelTask),
            [
                {
                    "id": f"lt_o_{i}",
                    "job_id": "j_orphan",
                    "conversation_id": f"co_{i}",
                    "status": "succeeded",
                    "attempts": 1,
                    "prompt_version": "v0.3",
                    "input_hash": "",
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "cost": 0.0,
                    "created_at": now,
                    "updated_at": now,
                }
                for i in range(3)
            ],
        )
        # 确保 labels 表为空（模拟异常脏态）
        db.execute(delete(Label).where(Label.job_id == "j_orphan"))
        db.commit()

    def gw_factory(_db, _job):
        return LLMGateway(
            provider=MockLLMProvider(),
            routing=ModelRoutingConfig(provider="mock", cheap="mock"),
            cache=LLMCache(None),
            session_factory=sf,
            retry_delays=(0.01,),
        )

    runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
    recovered = runner.recover_interrupted_jobs()
    assert "j_orphan" in recovered
    st = await runner.run_job("j_orphan")
    assert st == "succeeded"

    with sf() as db:
        cnt = len(list(db.scalars(select(Label).where(Label.job_id == "j_orphan")).all()))
        assert cnt == 3
    eng.dispose()
    _ = uuid.uuid4()


def test_visual_llm_env_save_mask_and_clear(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证可视化 .env 密钥接口：保存热生效、仅回显掩码、拦截换行注入与一键清除。"""
    env_file = tmp_path / ".env"
    env_file.write_text("# 保留注释\nLOG_LEVEL=INFO\nLLM_API_KEY=\n", encoding="utf-8")
    monkeypatch.setenv("JIANWEI_ENV_FILE", str(env_file))
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_BASE_URL", "")
    get_settings.cache_clear()

    try:
        app = create_app(enable_runner=False)
        with TestClient(app) as client:
            r0 = client.get("/api/settings/env")
            assert r0.status_code == 200
            assert r0.json()["has_api_key"] is False
            assert r0.json()["api_key_masked"] == ""

            # 保存密钥后响应仅含掩码，绝不泄露明文
            r1 = client.put(
                "/api/settings/env",
                json={"api_key": "sk-live-abcdef1234567890", "llm_base_url": "https://api.example.com/v1"},
            )
            assert r1.status_code == 200
            body = r1.json()
            assert body["has_api_key"] is True
            assert body["api_key_masked"] == "sk-l••••••••7890"
            assert body["llm_base_url"] == "https://api.example.com/v1"
            assert "abcdef123456" not in r1.text

            content = env_file.read_text(encoding="utf-8")
            assert "# 保留注释" in content
            assert "LOG_LEVEL=INFO" in content
            assert "LLM_API_KEY=sk-live-abcdef1234567890" in content
            assert "LLM_BASE_URL=https://api.example.com/v1" in content
            assert get_settings().llm_api_key == "sk-live-abcdef1234567890"

            # 拦截换行符注入
            r_bad = client.put("/api/settings/env", json={"api_key": "sk-bad\nFOO=bar"})
            assert r_bad.status_code == 400

            # 一键清除密钥
            r2 = client.delete("/api/settings/env/api-key")
            assert r2.status_code == 200
            assert r2.json()["has_api_key"] is False
            assert r2.json()["api_key_masked"] == ""
            assert "LLM_API_KEY=\n" in env_file.read_text(encoding="utf-8")
            assert get_settings().llm_api_key == ""
    finally:
        get_settings.cache_clear()


def test_llm_connection_probe_mock_and_openai_compatible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证测试连接：Mock 去重探测、缺参拦截、自动复用 .env 密钥与逐模型诊断脱敏。"""
    from app.core.errors import AppError
    from app.llm.interfaces import ProviderResponse, TokenUsage
    from app.llm.providers.openai_compatible import OpenAICompatibleProvider

    env_file = tmp_path / ".env"
    env_file.write_text("LLM_API_KEY=\nLLM_BASE_URL=\n", encoding="utf-8")
    monkeypatch.setenv("JIANWEI_ENV_FILE", str(env_file))
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_BASE_URL", "")
    get_settings.cache_clear()

    try:
        app = create_app(enable_runner=False)
        with TestClient(app) as client:
            # 1. Mock 模式下按唯一模型名去重返回 2 条结果
            r_mock = client.post(
                "/api/settings/llm/test",
                json={
                    "provider": "mock",
                    "cheap": "deepseek-chat",
                    "strong": "qwen-plus",
                    "judge": "qwen-plus",
                },
            )
            assert r_mock.status_code == 200
            mock_body = r_mock.json()
            assert mock_body["ok"] is True
            assert len(mock_body["results"]) == 2
            assert {r["model"] for r in mock_body["results"]} == {"deepseek-chat", "qwen-plus"}

            # 2. openai_compatible 缺 Base URL / 远程缺 Key
            r_no_url = client.post(
                "/api/settings/llm/test",
                json={"provider": "openai_compatible", "base_url": ""},
            )
            assert r_no_url.status_code == 200
            assert r_no_url.json()["ok"] is False

            r_no_key = client.post(
                "/api/settings/llm/test",
                json={
                    "provider": "openai_compatible",
                    "base_url": "https://api.example.com/v1",
                },
            )
            assert r_no_key.status_code == 200
            assert r_no_key.json()["ok"] is False

            # 3. 保存密钥后不传 api_key 自动复用 .env 密钥，并精准区分单模型成功/失败且不泄密
            secret = "sk-secret-probe-99998888"
            assert (
                client.put("/api/settings/env", json={"api_key": secret}).status_code == 200
            )

            seen_keys: list[str] = []

            async def _fake_generate(self, *, model: str, **_kwargs):
                seen_keys.append(self.api_key)
                if model == "deepseek-chat":
                    return ProviderResponse(
                        text="OK",
                        usage=TokenUsage(tokens_in=5, tokens_out=1),
                        model=model,
                    )
                raise AppError(
                    code="E_LLM_UPSTREAM",
                    message="上游模型调用被拒绝：HTTP 400",
                    status_code=502,
                    details={"body": f"Model Not Exist key={secret}"},
                )

            monkeypatch.setattr(OpenAICompatibleProvider, "generate", _fake_generate)

            r_mixed = client.post(
                "/api/settings/llm/test",
                json={
                    "provider": "openai_compatible",
                    "base_url": "https://api.deepseek.com/v1",
                    "cheap": "deepseek-chat",
                    "strong": "qwen-plus",
                    "judge": "qwen-plus",
                },
            )
            assert r_mixed.status_code == 200
            mixed = r_mixed.json()
            assert mixed["ok"] is False
            assert mixed["used_saved_key"] is True
            assert secret not in r_mixed.text
            assert seen_keys == [secret, secret]

            by_model = {r["model"]: r for r in mixed["results"]}
            assert by_model["deepseek-chat"]["ok"] is True
            assert by_model["qwen-plus"]["ok"] is False
            assert "[密钥]" in (by_model["qwen-plus"]["error"] or "")
    finally:
        get_settings.cache_clear()


def test_full_commit_persists_nonzero_row_total_and_skipped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回归验证：full 流式入库后 datasets.row_total/row_skipped 必须回填真实消费值。"""
    import json

    from sqlalchemy.orm import sessionmaker

    from app.api.deps import get_db
    from app.core.db import Base, create_db_engine

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'row_total_fix.db').as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    def _override_db():
        db = sf()
        try:
            yield db
        finally:
            db.close()

    try:
        app = create_app(enable_runner=False)
        app.dependency_overrides[get_db] = _override_db
        content = "\n".join(
            [
                json.dumps(
                    {
                        "conversation_id": "ok_1",
                        "messages": [{"role": "user", "content": "退款多久到账？"}],
                    },
                    ensure_ascii=False,
                ),
                "{bad json line",
                json.dumps(
                    {
                        "conversation_id": "ok_2",
                        "messages": [{"role": "user", "content": "如何修改收货地址？"}],
                    },
                    ensure_ascii=False,
                ),
            ]
        ).encode("utf-8")

        with TestClient(app) as client:
            up = client.post(
                "/api/datasets",
                files={"file": ("row_total_sample.jsonl", content, "application/jsonl")},
            )
            assert up.status_code == 201
            ds_id = up.json()["dataset_id"]

            sug = client.get(f"/api/datasets/{ds_id}/mapping/suggest").json()
            assert (
                client.post(
                    f"/api/datasets/{ds_id}/mapping",
                    json={"mapping": sug["mapping"]},
                ).status_code
                == 200
            )
            commit = client.post(
                f"/api/datasets/{ds_id}/commit",
                json={"sample_mode": "full"},
            )
            assert commit.status_code == 200
            assert commit.json()["row_total"] == 3
            assert commit.json()["row_skipped"] == 1

            listed = client.get("/api/datasets").json()["items"]
            item = next(x for x in listed if x["id"] == ds_id)
            assert item["row_total"] == 3
            assert item["row_skipped"] == 1
    finally:
        eng.dispose()
        get_settings.cache_clear()
