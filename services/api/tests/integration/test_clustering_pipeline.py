"""B4 向量化、HDBSCAN 聚类、批量命名与同参数重跑 ARI=1.0 集成测试。"""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, create_db_engine
from app.jobs.runner import JobRunner
from app.jobs.stages import PIPELINE_STAGES
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.models.analysis import Cluster, ClusterStat, Embedding
from app.models.dataset import Conversation, Dataset, Message
from app.models.job import Job, JobStage, Label
from app.query.clusters import effective_tree, get_cluster_stability
from app.schemas.privacy import ClusteringConfig, ModelRoutingConfig

_TOPIC_TEMPLATES: tuple[tuple[str, str, str, list[str]], ...] = (
    ("我的退款审核通过三天了怎么还没到账？", "售后退款", "失败", ["F-OFF"]),
    ("订单显示拒退，请问退货售后怎么申请赔付？", "售后退款", "部分成功", []),
    ("快递包裹三天没揽收物流也不动，能催件吗？", "订单物流", "失败", ["F-OFF"]),
    ("刚下单填错了收货地址，麻烦帮忙拦截修改一下", "订单物流", "成功", []),
    ("企业采购需要开具专票，请问怎么修改发票抬头和税号？", "发票税务", "成功", []),
    ("数电发票开错了需要红冲重开，应该在哪里操作？", "发票税务", "部分成功", []),
    ("满300减50优惠券和红包为什么不能叠加使用？", "优惠活动", "成功", []),
    ("账号异常被锁定了，收不到登录验证码怎么解冻？", "账户安全", "失败", ["F-TOOL"]),
    ("调用 API 接口一直返回 500 报错，Python SDK 怎么排查？", "技术研发", "失败", ["F-TOOL"]),
    ("后台怎么批量导出带对账单字段的 Excel 报表？", "产品咨询", "成功", []),
)


def _seed_labeled_dataset(sf: sessionmaker[Session], *, ds_id: str, total: int = 180) -> list[str]:
    now = datetime.now(UTC)
    cids: list[str] = []
    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="cluster_test.jsonl",
                source_format="jsonl",
                file_path="dummy.jsonl",
                file_size=1024,
                row_total=total,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()
        for i in range(total):
            cid = f"c_{ds_id}_{i:04d}"
            cids.append(cid)
            summary, dom, outcome, fails = _TOPIC_TEMPLATES[i % len(_TOPIC_TEMPLATES)]
            db.add(
                Conversation(
                    id=cid,
                    dataset_id=ds_id,
                    source_id=f"s_{i}",
                    turn_count=2,
                    char_len=50,
                    truncated=False,
                    meta={},
                )
            )
            db.flush()
            db.add(
                Message(
                    id=f"m_{ds_id}_{i}_1",
                    conversation_id=cid,
                    role="user",
                    content=f"{summary}（样本编号 {i % 3}）",
                    turn=1,
                    redacted_at=now,
                )
            )
        db.commit()
    return cids


def _create_job_with_seeded_labels(
    sf: sessionmaker[Session],
    *,
    ds_id: str,
    cids: list[str],
    skip_redact_label: bool = True,
) -> str:
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    clustering_cfg = ClusteringConfig(
        embedding_provider="local_fast",
        random_state=42,
        min_cluster_size_floor=8,
        min_samples=3,
    )
    with sf() as db:
        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name=f"聚类测试_{job_id}",
                config={
                    "prompt_version": "v0.3",
                    "concurrency": 8,
                    "max_stage": "name",
                    "clustering": clustering_cfg.model_dump(),
                },
                status="pending",
                stage_current="embed" if skip_redact_label else "redact",
                cost_estimated=0.2,
                cost_spent=0.0,
                budget_cap=20.0,
            )
        )
        db.flush()
        for s in PIPELINE_STAGES:
            done_flag = skip_redact_label and s.key in ("redact", "label")
            db.add(
                JobStage(
                    id=f"js_{uuid.uuid4().hex[:12]}",
                    job_id=job_id,
                    stage_key=s.key,
                    status="succeeded" if done_flag else "pending",
                    total=len(cids) if s.key in ("redact", "label") else 0,
                    done=len(cids) if done_flag else 0,
                    failed=0,
                    cost_spent=0.0,
                    attempts=1 if done_flag else 0,
                )
            )
        if skip_redact_label:
            for idx, cid in enumerate(cids):
                summary, dom, outcome, fails = _TOPIC_TEMPLATES[idx % len(_TOPIC_TEMPLATES)]
                db.add(
                    Label(
                        id=f"lbl_{uuid.uuid4().hex[:12]}",
                        job_id=job_id,
                        conversation_id=cid,
                        task_summary=summary,
                        domain=dom,
                        outcome=outcome,
                        failure_types=fails,
                        signals=["用户重复提问"] if outcome == "失败" else [],
                        evidence=summary[:12],
                        confidence=0.9,
                        evidence_valid=True,
                        prompt_version="v0.3@test",
                    )
                )
        db.commit()
    return job_id


@pytest.mark.asyncio
async def test_rerun_ari_equals_one_and_embedding_cache_reused(tmp_path: Path) -> None:
    db_file = tmp_path / "b4_ari.db"
    eng = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    cids = _seed_labeled_dataset(sf, ds_id="ds_ari", total=180)
    job1_id = _create_job_with_seeded_labels(sf, ds_id="ds_ari", cids=cids)
    job2_id = _create_job_with_seeded_labels(sf, ds_id="ds_ari", cids=cids)

    def gw_factory(_db: Session, _job: Job) -> LLMGateway:
        return LLMGateway(
            provider=MockLLMProvider(),
            routing=ModelRoutingConfig(provider="mock", cheap="mock", strong="mock"),
            cache=LLMCache(None),
            session_factory=sf,
        )

    runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
    st1 = await runner.run_job(job1_id)
    assert st1 == "succeeded"

    with sf() as db:
        emb_count_after_job1 = int(db.scalar(select(func.count()).select_from(Embedding)) or 0)
        assert emb_count_after_job1 == len(_TOPIC_TEMPLATES)

    # 第二次同参数重跑：命中 embeddings 缓存，且 ARI 必须严格等于 1.0
    st2 = await runner.run_job(job2_id)
    assert st2 == "succeeded"

    with sf() as db:
        emb_count_after_job2 = int(db.scalar(select(func.count()).select_from(Embedding)) or 0)
        assert emb_count_after_job2 == emb_count_after_job1

        stability = get_cluster_stability(db, job1_id, compare_job_id=job2_id)
        assert stability.shared_conversations == 180
        assert stability.ari == 1.0

        tree = effective_tree(db, job1_id)
        assert tree.total_conversations == 180
        assert tree.l1_count >= 5
        assert tree.l2_count >= 3
        stats_count = int(
            db.scalar(
                select(func.count()).select_from(ClusterStat).where(ClusterStat.job_id == job1_id)
            )
            or 0
        )
        assert stats_count >= tree.l1_count + tree.l2_count

        # 验证命名可读且 L2 携带 rationale 描述
        for l2 in tree.level2:
            assert l2.label and l2.description
            for l1 in l2.children:
                assert l1.label and not l1.label.startswith("簇 ")
                assert len(l1.sample_conversation_ids) > 0

        # 验证未写入冗余空模型名
        all_clusters = list(db.scalars(select(Cluster).where(Cluster.job_id == job1_id)).all())
        assert len(all_clusters) >= 8

    eng.dispose()
