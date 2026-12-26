"""一键填充完整只读示例报告（100 条精选对话 -> 7 阶段全链路 -> 机会排序与评测集）。"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import Base, SessionLocal, engine
from app.jobs.evalcases_actions import patch_eval_case
from app.jobs.opportunities_service import decide_opportunity
from app.jobs.runner import JobRunner
from app.jobs.stages import PIPELINE_STAGES
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.models.analysis import Cluster, Opportunity
from app.models.dataset import Conversation, Dataset, Message, RedactionStat
from app.models.eval import EvalCase
from app.models.job import Job, JobStage
from app.privacy.redactor import StatefulRedactor
from app.privacy.rules import default_redaction_rules
from app.schemas.evalcases import EvalCasePatchRequest, EvalRubricPayload
from app.schemas.opportunities import OpportunityDecisionRequest
from app.schemas.privacy import ModelPricing, ModelRoutingConfig

DEMO_DATASET_ID = "ds_demo_100"
DEMO_JOB_ID = "demo"
DEFAULT_DEMO_PATH = Path(__file__).resolve().parents[1] / "data" / "demo" / "demo_100.jsonl"


async def seed_demo_data(
    session_factory: sessionmaker[Session] = SessionLocal,
    *,
    demo_path: Path = DEFAULT_DEMO_PATH,
    reset: bool = False,
) -> dict[str, object]:
    """幂等写入预置 100 条示例报告（is_demo=True），并完成采纳/忽略与部分用例审核状态预置。"""
    with session_factory() as db:
        existing_job = db.get(Job, DEMO_JOB_ID)
        if existing_job is not None and not reset:
            cl_cnt = len(
                list(
                    db.scalars(
                        select(Cluster).where(Cluster.job_id == DEMO_JOB_ID, Cluster.level == 1)
                    ).all()
                )
            )
            opp_cnt = len(
                list(
                    db.scalars(
                        select(Opportunity).where(Opportunity.job_id == DEMO_JOB_ID)
                    ).all()
                )
            )
            ev_rows = list(
                db.scalars(
                    select(EvalCase).where(
                        EvalCase.job_id == DEMO_JOB_ID,
                        EvalCase.dedup_group.is_(None),
                    )
                ).all()
            )
            return {
                "status": "already_exists",
                "dataset_id": DEMO_DATASET_ID,
                "job_id": DEMO_JOB_ID,
                "conversations": 100,
                "clusters_l1": cl_cnt,
                "opportunities": opp_cnt,
                "eval_cases_primary": len(ev_rows),
                "eval_cases_confirmed": sum(1 for r in ev_rows if r.status == "confirmed"),
            }

        if reset:
            db.execute(delete(Job).where(Job.id == DEMO_JOB_ID))
            db.execute(delete(Dataset).where(Dataset.id == DEMO_DATASET_ID))
            db.commit()

        raw_lines = [
            ln for ln in demo_path.read_text(encoding="utf-8").splitlines() if ln.strip()
        ]
        now = datetime.now(UTC)
        redactor = StatefulRedactor(default_redaction_rules())

        ds = Dataset(
            id=DEMO_DATASET_ID,
            name="示例报告 · 客服对话样例",
            source_format="jsonl",
            file_path=str(demo_path),
            file_size=demo_path.stat().st_size,
            row_total=len(raw_lines),
            row_skipped=0,
            skip_reasons={},
            mapping={"mode": "jsonl", "id_field": "conversation_id", "messages_field": "messages"},
            sample_mode="full",
            created_at=now,
        )
        db.add(ds)
        db.flush()

        for row_idx, line in enumerate(raw_lines):
            item = json.loads(line)
            conv_id = f"c_demo_{row_idx:03d}"
            started_raw = item.get("started_at")
            started_at = (
                datetime.fromisoformat(started_raw.replace("Z", "+00:00"))
                if isinstance(started_raw, str)
                else now
            )
            msgs_raw = item.get("messages") or []
            total_chars = 0
            db.add(
                Conversation(
                    id=conv_id,
                    dataset_id=DEMO_DATASET_ID,
                    source_id=str(item.get("conversation_id") or conv_id),
                    started_at=started_at,
                    turn_count=len(msgs_raw),
                    char_len=0,
                    truncated=False,
                    meta={},
                    created_at=now,
                )
            )
            db.flush()

            for t_idx, m in enumerate(msgs_raw, start=1):
                clean_text = redactor(str(m.get("content") or ""))
                total_chars += len(clean_text)
                db.add(
                    Message(
                        id=f"m_demo_{row_idx:03d}_{t_idx}",
                        conversation_id=conv_id,
                        role=str(m.get("role") or "user"),
                        content=clean_text,
                        turn=t_idx,
                        redacted_at=now,
                    )
                )
            conv_obj = db.get(Conversation, conv_id)
            if conv_obj is not None:
                conv_obj.char_len = total_chars

        for rule_id, hits in redactor.hit_counts.items():
            if hits > 0:
                db.add(
                    RedactionStat(
                        id=f"rs_demo_{rule_id}",
                        dataset_id=DEMO_DATASET_ID,
                        rule_id=rule_id,
                        hit_count=hits,
                    )
                )

        job = Job(
            id=DEMO_JOB_ID,
            dataset_id=DEMO_DATASET_ID,
            name="示例报告 · 客服对话样例",
            status="pending",
            stage_current="redact",
            is_demo=True,
            cost_estimated=0.35,
            cost_spent=0.0,
            budget_cap=60.0,
            config={
                "prompt_version": "v0.3",
                "concurrency": 16,
                "template": "full_report",
                "provider": "mock",
                "max_stage": "evalgen",
                "clustering": {
                    "embedding_provider": "local_fast",
                    "embedding_model": "BAAI/bge-m3",
                    "batch_size": 32,
                    "random_state": 42,
                    "umap_threshold": 3000,
                    "umap_n_components": 5,
                    "min_cluster_size_ratio": 0.005,
                    "min_cluster_size_floor": 4,
                    "min_samples": 2,
                    "tail_share_threshold": 0.02,
                    "max_named_clusters": 40,
                },
            },
            created_at=now,
        )
        db.add(job)
        db.flush()

        for s in PIPELINE_STAGES:
            is_redact = s.key == "redact"
            db.add(
                JobStage(
                    id=f"js_demo_{s.key}",
                    job_id=DEMO_JOB_ID,
                    stage_key=s.key,
                    status="succeeded" if is_redact else "pending",
                    total=len(raw_lines) if is_redact else 0,
                    done=len(raw_lines) if is_redact else 0,
                    failed=0,
                    cost_spent=0.0,
                    attempts=1 if is_redact else 0,
                    started_at=now if is_redact else None,
                    finished_at=now if is_redact else None,
                )
            )
        db.commit()

    def gw_factory(_db: Session, _job: Job) -> LLMGateway:
        return LLMGateway(
            provider=MockLLMProvider(),
            routing=ModelRoutingConfig(
                provider="mock",
                cheap="mock",
                strong="mock",
                judge="mock",
            ),
            pricing={"mock": ModelPricing(in_per_1m=2.0, out_per_1m=8.0)},
            cache=LLMCache(None),
            session_factory=session_factory,
            retry_delays=(0.01, 0.02),
        )

    runner = JobRunner(session_factory=session_factory, gateway_factory=gw_factory)
    final_status = await runner.run_job(DEMO_JOB_ID)
    if final_status != "succeeded":
        raise RuntimeError(f"预置示例任务未能正常结束：status={final_status}")

    # 预置机会采纳/忽略状态与评测集人工审核成果，确保工作台指标完整饱满
    with session_factory() as db:
        opps = list(
            db.scalars(
                select(Opportunity)
                .where(Opportunity.job_id == DEMO_JOB_ID)
                .order_by(Opportunity.rank.asc())
            ).all()
        )
        for idx, opp in enumerate(opps):
            if idx < min(2, len(opps)):
                decide_opportunity(
                    db, opp.id, OpportunityDecisionRequest(status="adopted"), allow_demo=True
                )
            elif len(opps) >= 3 and idx == len(opps) - 1:
                decide_opportunity(
                    db,
                    opp.id,
                    OpportunityDecisionRequest(
                        status="ignored",
                        ignore_reason="排期延后至下季度统一改造",
                    ),
                    allow_demo=True,
                )

        prim_evals = list(
            db.scalars(
                select(EvalCase)
                .where(
                    EvalCase.job_id == DEMO_JOB_ID,
                    EvalCase.dedup_group.is_(None),
                )
                .order_by(EvalCase.created_at.asc(), EvalCase.id.asc())
            ).all()
        )
        n_eval = len(prim_evals)
        if n_eval > 0:
            # 确认约 75–85%，驳回 1 条（若 >=3 条），保留最后 1 条待审核供工作台体验
            reject_idx = n_eval - 2 if n_eval >= 4 else -1
            confirm_cutoff = max(1, n_eval - (2 if n_eval >= 4 else 1))
            for idx, ev in enumerate(prim_evals):
                if idx == 0:
                    cur_must = list((ev.rubric or {}).get("must") or [])
                    cur_must_not = list((ev.rubric or {}).get("must_not") or [])
                    patch_eval_case(
                        db,
                        ev.id,
                        EvalCasePatchRequest(
                            status="confirmed",
                            rubric=EvalRubricPayload(
                                must=cur_must or ["给出清晰到账时间窗与人工工单入口"],
                                must_not=cur_must_not or ["仅使用安抚模板空洞敷衍"],
                            ),
                            review_ms=1450,
                        ),
                        allow_demo=True,
                    )
                elif idx == reject_idx:
                    patch_eval_case(
                        db,
                        ev.id,
                        EvalCasePatchRequest(
                            status="rejected",
                            reject_reason="问题过于宽泛，缺乏可测焦点",
                            review_ms=1100,
                        ),
                        allow_demo=True,
                    )
                elif idx < confirm_cutoff:
                    patch_eval_case(
                        db,
                        ev.id,
                        EvalCasePatchRequest(status="confirmed", review_ms=980),
                        allow_demo=True,
                    )

        cl_cnt = len(
            list(
                db.scalars(
                    select(Cluster).where(Cluster.job_id == DEMO_JOB_ID, Cluster.level == 1)
                ).all()
            )
        )
        ev_after = list(
            db.scalars(
                select(EvalCase).where(
                    EvalCase.job_id == DEMO_JOB_ID,
                    EvalCase.dedup_group.is_(None),
                )
            ).all()
        )
        return {
            "status": "seeded",
            "dataset_id": DEMO_DATASET_ID,
            "job_id": DEMO_JOB_ID,
            "conversations": len(raw_lines),
            "clusters_l1": cl_cnt,
            "opportunities": len(opps),
            "eval_cases_primary": len(ev_after),
            "eval_cases_confirmed": sum(1 for r in ev_after if r.status == "confirmed"),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="一键生成见微预置示例报告（demo）")
    parser.add_argument("--reset", action="store_true", help="重建已存在的 demo 示例数据")
    parser.add_argument(
        "--fixture",
        type=Path,
        default=DEFAULT_DEMO_PATH,
        help="示例对话 JSONL 路径",
    )
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    summary = asyncio.run(seed_demo_data(SessionLocal, demo_path=args.fixture, reset=args.reset))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
