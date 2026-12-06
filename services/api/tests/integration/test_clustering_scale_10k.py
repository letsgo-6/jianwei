"""1 万条已打标会话端到端向量化 + HDBSCAN + 批量命名压测（要求 ≤ 8 分钟 / 480s）。"""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, create_db_engine
from app.jobs.runner import JobRunner
from app.jobs.stages import PIPELINE_STAGES
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.models.analysis import ClusterStat
from app.models.dataset import Conversation, Dataset
from app.models.job import Job, JobStage, Label
from app.query.clusters import effective_tree
from app.schemas.privacy import ClusteringConfig, ModelRoutingConfig

_BASE_TOPICS = (
    "退款审核三天还没到账怎么办",
    "订单拒退后怎么申请退货售后赔付",
    "快递物流停滞两天一直不揽收怎么催件",
    "下单填错了收货地址请求拦截修改",
    "企业采购专票抬头和税号怎么变更",
    "数电发票开错了需要红冲重开怎么办",
    "满减优惠券和红包结算为什么不能叠加",
    "账号锁定收不到登录验证码怎么解冻",
    "会员自动续费扣款了怎么关闭订阅并退费",
    "Python 调用接口报错 500 超时怎么排查",
    "SQL 查询统计指标出现异常延迟如何优化",
    "后台批量导出对账单 Excel 报表失败",
)
_SUMMARIES_VARIANTS = [
    f"第{k}号诉求：{_BASE_TOPICS[k % 12]}（区段 {k // 12}）"
    for k in range(1200)
]


@pytest.mark.asyncio
async def test_10k_embed_cluster_name_under_8_minutes(tmp_path: Path) -> None:
    db_file = tmp_path / "cluster_10k.db"
    eng = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=eng)
    sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)

    now = datetime.now(UTC)
    ds_id = "ds_cl10k"
    job_id = f"job_{uuid.uuid4().hex[:10]}"

    with sf() as db:
        db.add(
            Dataset(
                id=ds_id,
                name="cluster_10k.jsonl",
                source_format="jsonl",
                file_path="c10k.jsonl",
                file_size=2048,
                row_total=10_000,
                row_skipped=0,
                skip_reasons={},
                mapping={},
                sample_mode="full",
            )
        )
        db.flush()

        convs = []
        lbls = []
        for i in range(10_000):
            cid = f"c10k_{i:05d}"
            summary = _SUMMARIES_VARIANTS[i % len(_SUMMARIES_VARIANTS)]
            convs.append(
                {
                    "id": cid,
                    "dataset_id": ds_id,
                    "source_id": f"s_{i}",
                    "turn_count": 2,
                    "char_len": 40,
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
                    "task_summary": summary,
                    "domain": "综合",
                    "outcome": "失败" if i % 4 == 0 else "成功",
                    "failure_types": ["F-OFF"] if i % 4 == 0 else [],
                    "signals": ["投诉"] if i % 5 == 0 else [],
                    "evidence": summary[:12],
                    "confidence": 0.9,
                    "evidence_valid": True,
                    "prompt_version": "v0.3@scale",
                    "created_at": now,
                }
            )
            if len(convs) >= 2000:
                db.execute(insert(Conversation), convs)
                convs.clear()
        if convs:
            db.execute(insert(Conversation), convs)
        db.flush()

        c_cfg = ClusteringConfig(
            embedding_provider="local_fast",
            random_state=42,
            umap_threshold=3000,
        )
        db.add(
            Job(
                id=job_id,
                dataset_id=ds_id,
                name="1万条聚类压测",
                config={
                    "prompt_version": "v0.3",
                    "concurrency": 16,
                    "max_stage": "name",
                    "clustering": c_cfg.model_dump(),
                },
                status="pending",
                stage_current="embed",
                cost_estimated=0.5,
                cost_spent=0.0,
                budget_cap=30.0,
            )
        )
        db.flush()

        for idx in range(0, len(lbls), 2000):
            db.execute(insert(Label), lbls[idx : idx + 2000])

        for s in PIPELINE_STAGES:
            done_flag = s.key in ("redact", "label")
            db.add(
                JobStage(
                    id=f"js_{uuid.uuid4().hex[:12]}",
                    job_id=job_id,
                    stage_key=s.key,
                    status="succeeded" if done_flag else "pending",
                    total=10_000 if done_flag else 0,
                    done=10_000 if done_flag else 0,
                    failed=0,
                    cost_spent=0.0,
                    attempts=1 if done_flag else 0,
                )
            )
        db.commit()

    def gw_factory(_db: Session, _job: Job) -> LLMGateway:
        return LLMGateway(
            provider=MockLLMProvider(),
            routing=ModelRoutingConfig(provider="mock", cheap="mock", strong="mock"),
            cache=LLMCache(None),
            session_factory=sf,
        )

    runner = JobRunner(session_factory=sf, gateway_factory=gw_factory)
    t0 = time.perf_counter()
    status = await runner.run_job(job_id)
    elapsed = time.perf_counter() - t0

    assert status == "succeeded"
    assert elapsed <= 480.0, f"1 万条向量化+聚类超时：{elapsed:.2f}s"

    with sf() as db:
        job = db.get(Job, job_id)
        assert job is not None
        assert bool((job.config or {}).get("reduced_used")) is True
        tree = effective_tree(db, job_id)
        assert tree.total_conversations == 10_000
        assert tree.l1_count >= 10
        assert tree.l2_count >= 3
        stats_cnt = int(
            db.scalar(
                select(func.count()).select_from(ClusterStat).where(ClusterStat.job_id == job_id)
            )
            or 0
        )
        assert stats_cnt > 0

    eng.dispose()
