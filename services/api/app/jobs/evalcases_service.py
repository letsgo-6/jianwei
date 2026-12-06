"""B7 评测用例生成编排与人工审核持久化服务。"""

import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.analysis.evalcases import (
    EvalCandidate,
    MessageSnapshot,
    compute_input_hash,
    deduplicate_candidates_in_cluster,
    extract_input_and_user_context,
    generate_eval_rubrics,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.interfaces import LLMClient
from app.llm.providers.mock import MockLLMProvider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider
from app.llm.retry import AdaptiveConcurrency, TokenBucketRateLimiter
from app.models.analysis import Cluster, ClusterMember, ClusterStat, Opportunity
from app.models.dataset import Conversation, Message
from app.models.eval import EvalCase
from app.models.job import Job, JobStage, Label
from app.privacy.settings_service import get_clustering_config, get_model_routing, get_pricing
from app.query.evalcases import compute_eval_case_stats
from app.schemas.evalcases import (
    EvalCaseGenerateRequest,
    EvalCaseGenerateResponse,
)
from app.schemas.privacy import ClusteringConfig


def _build_gateway_for_session(db: Session, job: Job) -> LLMGateway:
    routing = get_model_routing(db)
    pricing = get_pricing(db)
    cfg = job.config or {}
    provider_name = str(cfg.get("provider") or routing.provider or "mock")
    if provider_name == "openai_compatible":
        settings = get_settings()
        provider = OpenAICompatibleProvider(
            base_url=routing.base_url or settings.llm_base_url,
            api_key=settings.llm_api_key,
        )
    else:
        provider = MockLLMProvider()
        routing = routing.model_copy(update={"provider": "mock"})

    concurrency_limit = int(cfg.get("concurrency") or 16)
    cache_db = get_settings().resolved_data_dir / "llm_cache.sqlite"
    bind = db.get_bind()
    sf = sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False)
    return LLMGateway(
        provider=provider,
        routing=routing,
        pricing=pricing,
        cache=LLMCache(cache_db),
        session_factory=sf,
        rate_limiter=TokenBucketRateLimiter(routing.requests_per_minute),
        concurrency=AdaptiveConcurrency(max_concurrency=concurrency_limit),
    )


def _pick_primary_failure_type(failures: list[str], outcome: str) -> str:
    for ft in failures:
        if str(ft).strip():
            return str(ft).strip()
    return "F-OFF" if outcome == "部分成功" else "F-INT"


async def run_evalcases_generation_for_job(
    db: Session,
    *,
    job_id: str,
    llm: LLMClient,
    clustering_cfg: ClusteringConfig,
    cluster_ids: list[str] | None = None,
    opportunity_id: str | None = None,
    max_cases: int = 50,
) -> tuple[EvalCaseGenerateResponse, float]:
    """为指定任务（全量失败簇 / 指定簇 / 指定机会卡片）生成去重且带 Rubric 的评测用例。"""
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )

    target_cluster_ids: set[str] = set(cluster_ids or [])
    if opportunity_id:
        opp = db.get(Opportunity, opportunity_id)
        if opp is None or opp.job_id != job_id:
            raise AppError(
                code="E_OPPORTUNITY_NOT_FOUND",
                message=f"没有找到机会卡片：{opportunity_id}",
                status_code=404,
                details={"opportunity_id": opportunity_id},
            )
        target_cluster_ids.add(opp.cluster_id)

    l1_clusters = list(
        db.scalars(
            select(Cluster).where(Cluster.job_id == job_id, Cluster.level == 1)
        ).all()
    )
    if target_cluster_ids:
        l1_clusters = [c for c in l1_clusters if c.id in target_cluster_ids]
    cluster_by_id = {c.id: c for c in l1_clusters}

    # 如果按特定簇过滤但未找到 L1（例如传入的是 L2 簇 ID），扩展包含其下全部 L1 子簇
    if target_cluster_ids and not l1_clusters:
        l1_clusters = list(
            db.scalars(
                select(Cluster).where(
                    Cluster.job_id == job_id,
                    Cluster.level == 1,
                    Cluster.parent_id.in_(list(target_cluster_ids)),
                )
            ).all()
        )
        cluster_by_id = {c.id: c for c in l1_clusters}

    stats_rows = list(
        db.scalars(select(ClusterStat).where(ClusterStat.job_id == job_id)).all()
    )
    stats_by_cid = {st.cluster_id: st for st in stats_rows}

    # 按失败贡献度排序筛选目标簇
    sorted_clusters = sorted(
        l1_clusters,
        key=lambda c: (
            -(
                (stats_by_cid[c.id].failure_rate * stats_by_cid[c.id].size)
                if c.id in stats_by_cid
                else 0.0
            ),
            c.id,
        ),
    )
    chosen_cids = [c.id for c in sorted_clusters]

    # 拉取候选簇成员与失败/部分成功打标
    cm_by_conv: dict[str, str] = {}
    if chosen_cids:
        for cm in db.scalars(
            select(ClusterMember).where(
                ClusterMember.job_id == job_id,
                ClusterMember.cluster_id.in_(chosen_cids),
            )
        ).all():
            cm_by_conv[cm.conversation_id] = cm.cluster_id

    labels = list(
        db.scalars(
            select(Label)
            .where(
                Label.job_id == job_id,
                Label.outcome.in_(["失败", "部分成功"]),
            )
            .order_by(Label.confidence.desc(), Label.conversation_id.asc())
        ).all()
    )
    if target_cluster_ids:
        labels = [lb for lb in labels if lb.conversation_id in cm_by_conv]

    # 若没有任何失败簇绑定（极少边界情况），允许使用所有失败/部分成功标签并归入首簇或空簇
    labels = labels[: max_cases * 2]

    conv_ids = [lb.conversation_id for lb in labels]
    conv_src: dict[str, str] = {}
    msgs_by_conv: dict[str, list[MessageSnapshot]] = defaultdict(list)
    for start in range(0, len(conv_ids), 800):
        chunk = conv_ids[start : start + 800]
        for cv in db.scalars(select(Conversation).where(Conversation.id.in_(chunk))).all():
            conv_src[cv.id] = cv.source_id
        for msg in db.scalars(
            select(Message)
            .where(Message.conversation_id.in_(chunk))
            .order_by(Message.conversation_id.asc(), Message.turn.asc())
        ).all():
            msgs_by_conv[msg.conversation_id].append(
                MessageSnapshot(
                    id=msg.id,
                    role=msg.role,
                    content=msg.content,
                    turn=msg.turn,
                )
            )

    existing_keys = {
        (row.source_conversation_id, row.input_hash)
        for row in db.scalars(select(EvalCase).where(EvalCase.job_id == job_id)).all()
    }
    existing_rows = list(db.scalars(select(EvalCase).where(EvalCase.job_id == job_id)).all())

    raw_candidates: list[EvalCandidate] = []
    skipped_existing = 0
    for idx, lb in enumerate(labels):
        cid = lb.conversation_id
        cl_id = cm_by_conv.get(cid)
        cl_label = cluster_by_id[cl_id].label if (cl_id and cl_id in cluster_by_id) else "通用场景"
        input_text, ctx_items, assistant_snippet = extract_input_and_user_context(
            msgs_by_conv.get(cid, []),
            evidence_message_id=lb.evidence_message_id,
            evidence_text=lb.evidence,
            fallback_summary=lb.task_summary,
        )
        in_hash = compute_input_hash(input_text)
        if (cid, in_hash) in existing_keys:
            skipped_existing += 1
            continue

        raw_candidates.append(
            EvalCandidate(
                case_key=f"cand_{idx}_{cid[:8]}",
                source_conversation_id=cid,
                source_id=conv_src.get(cid, cid),
                cluster_id=cl_id,
                cluster_label=cl_label,
                failure_type=_pick_primary_failure_type(lb.failure_types or [], lb.outcome),
                confidence=float(lb.confidence or 0.0),
                input=input_text,
                input_hash=in_hash,
                context=ctx_items,
                assistant_failure_snippet=assistant_snippet,
            )
        )

    deduped, _ = deduplicate_candidates_in_cluster(
        raw_candidates,
        clustering_cfg=clustering_cfg,
    )

    # 截断主用例不超过 max_cases，并保留这些主用例所折叠的重复项
    primary_cands = [c for c in deduped if c.is_primary][:max_cases]
    kept_primary_keys = {c.case_key for c in primary_cands}
    dup_cands = [
        c
        for c in deduped
        if (not c.is_primary and c.dedup_parent_key in kept_primary_keys)
    ]

    rubrics_by_key, llm_cost = await generate_eval_rubrics(
        primary_cands,
        llm=llm,
        job_id=job_id,
    )

    primary_id_by_key: dict[str, str] = {}
    new_rows: list[EvalCase] = []
    for cand in primary_cands:
        eid = f"eval_{uuid.uuid4().hex[:12]}"
        primary_id_by_key[cand.case_key] = eid
        rub = rubrics_by_key[cand.case_key]
        new_rows.append(
            EvalCase(
                id=eid,
                job_id=job_id,
                source_conversation_id=cand.source_conversation_id,
                cluster_id=cand.cluster_id,
                failure_type=cand.failure_type,
                input=cand.input,
                input_hash=cand.input_hash,
                context=[c.model_dump() for c in cand.context],
                rubric=rub.model_dump(),
                status="draft",
                edited=False,
                reject_reason=None,
                review_ms=None,
                dedup_group=None,
            )
        )

    for dup in dup_cands:
        parent_id = primary_id_by_key.get(dup.dedup_parent_key or "")
        if not parent_id:
            continue
        parent_rub = rubrics_by_key[dup.dedup_parent_key or ""]
        new_rows.append(
            EvalCase(
                id=f"eval_{uuid.uuid4().hex[:12]}",
                job_id=job_id,
                source_conversation_id=dup.source_conversation_id,
                cluster_id=dup.cluster_id,
                failure_type=dup.failure_type,
                input=dup.input,
                input_hash=dup.input_hash,
                context=[c.model_dump() for c in dup.context],
                rubric=parent_rub.model_dump(),
                status="draft",
                edited=False,
                reject_reason=None,
                review_ms=None,
                dedup_group=parent_id,
            )
        )

    if new_rows:
        db.add_all(new_rows)
        db.commit()

    all_after = existing_rows + new_rows
    stats = compute_eval_case_stats(all_after)

    stage = db.scalar(
        select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "evalgen")
    )
    stage_id = stage.id if stage is not None else ""
    if stage is not None:
        now = datetime.now(UTC)
        db.execute(
            update(JobStage)
            .where(JobStage.id == stage.id)
            .values(
                status="succeeded",
                total=stats.total_primary,
                done=stats.total_primary,
                cost_spent=float(stage.cost_spent or 0.0) + llm_cost,
                finished_at=now,
            )
        )
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(cost_spent=float(job.cost_spent or 0.0) + llm_cost)
        )
        db.commit()

    return (
        EvalCaseGenerateResponse(
            job_id=job_id,
            job_stage_id=stage_id,
            created_count=len(primary_cands),
            skipped_existing_count=skipped_existing,
            dedup_folded_count=len(dup_cands),
            total_primary=stats.total_primary,
        ),
        llm_cost,
    )


async def execute_evalcases_generation(
    db: Session,
    job_id: str,
    payload: EvalCaseGenerateRequest,
) -> EvalCaseGenerateResponse:
    """手动触发（从簇详情或机会卡片一键生成）评测集草稿。"""
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )
    clustering_cfg = get_clustering_config(db)
    gateway = _build_gateway_for_session(db, job)
    res, _cost = await run_evalcases_generation_for_job(
        db,
        job_id=job_id,
        llm=gateway,
        clustering_cfg=clustering_cfg,
        cluster_ids=payload.cluster_ids,
        opportunity_id=payload.opportunity_id,
        max_cases=payload.max_cases,
    )
    return res
