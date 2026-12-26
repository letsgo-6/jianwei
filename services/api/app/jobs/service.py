"""分析任务服务层：成本预估、创建、列表、详情、续跑与取消。"""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.metrics import compute_failure_rate
from app.jobs.estimator import estimate_job_cost_and_duration, resolve_prompt_fingerprint
from app.jobs.guards import ensure_job_writable
from app.jobs.progress import progress_tracker
from app.jobs.queue import enqueue_job
from app.jobs.stages import PIPELINE_STAGES, STAGE_LABELS
from app.models.dataset import Conversation, Dataset, Message
from app.models.job import Job, JobStage, Label, LabelTask
from app.privacy.boundary import prepare_for_llm
from app.privacy.settings_service import get_clustering_config, get_model_routing, get_pricing
from app.schemas.jobs import (
    EstimateBreakdownItem,
    JobActionResponse,
    JobCreateRequest,
    JobCreateResponse,
    JobDetailResponse,
    JobEstimateRequest,
    JobEstimateResponse,
    JobListResponse,
    JobStageRead,
    JobSummary,
)


def _require_dataset(db: Session, dataset_id: str) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise AppError(
            code="E_DATASET_NOT_FOUND",
            message=f"未找到数据集：{dataset_id}",
            status_code=404,
            details={"dataset_id": dataset_id},
        )
    return dataset


def _require_job(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )
    return job


def _sample_prepared_texts(db: Session, dataset_id: str, limit: int = 20) -> list[str]:
    conv_ids = list(
        db.scalars(
            select(Conversation.id)
            .where(Conversation.dataset_id == dataset_id)
            .order_by(Conversation.created_at.asc())
            .limit(limit)
        ).all()
    )
    texts: list[str] = []
    for cid in conv_ids:
        msgs = list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == cid)
                .order_by(Message.turn.asc())
            ).all()
        )
        if msgs:
            texts.append(prepare_for_llm(msgs, conversation_id=cid).text)
    return texts


def estimate_job(db: Session, payload: JobEstimateRequest) -> JobEstimateResponse:
    """抽样 20 条脱敏会话实测平均 token，计算预期成本与时长。"""
    dataset = _require_dataset(db, payload.dataset_id)
    prompt_fingerprint = resolve_prompt_fingerprint("label", payload.prompt_version)

    total_in_db = int(
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.dataset_id == dataset.id)
        )
        or 0
    )
    if payload.sample_mode == "random" and payload.sample_size:
        target_count = (
            min(total_in_db, payload.sample_size)
            if total_in_db > 0
            else payload.sample_size
        )
    else:
        target_count = total_in_db

    routing = get_model_routing(db)
    pricing = get_pricing(db)
    model_name = routing.cheap

    sample_texts = _sample_prepared_texts(db, dataset.id, limit=20)
    avg_in, avg_out, total_cost, duration_sec = estimate_job_cost_and_duration(
        sample_texts,
        target_count,
        model=model_name,
        pricing=pricing,
        max_stage=payload.max_stage,
        template=payload.template,
    )

    fixed_cost = 0.0
    if target_count >= 10:
        if payload.max_stage == "name":
            fixed_cost = 0.02
        elif payload.template == "eval_only":
            fixed_cost = 0.035
        elif payload.max_stage == "evalgen":
            fixed_cost = 0.05
    label_cost = round(max(0.0, total_cost - fixed_cost), 4)
    breakdown = [
        EstimateBreakdownItem(
            stage="label",
            label="打标（含 10% 重试冗余）",
            model=model_name,
            estimated_cost=label_cost,
        )
    ]
    extra_cost = round(max(0.0, total_cost - label_cost), 4)
    if extra_cost > 0:
        breakdown.append(
            EstimateBreakdownItem(
                stage="downstream",
                label="聚类命名 / 机会排序 / 评测出题"
                if payload.template != "eval_only"
                else "聚类命名 / 评测用例生成",
                model=routing.strong,
                estimated_cost=extra_cost,
            )
        )

    return JobEstimateResponse(
        dataset_id=dataset.id,
        conversation_count=target_count,
        avg_input_tokens=avg_in,
        avg_output_tokens=avg_out,
        cost=total_cost,
        duration_sec=duration_sec,
        model=model_name,
        prompt_version=prompt_fingerprint,
        breakdown=breakdown,
    )


async def create_and_start_job(db: Session, payload: JobCreateRequest) -> JobCreateResponse:
    """创建分析任务记录（含 7 个阶段初始化）并投入异步调度队列。"""
    dataset = _require_dataset(db, payload.dataset_id)
    conv_count = int(
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.dataset_id == dataset.id)
        )
        or 0
    )
    if conv_count == 0:
        raise AppError(
            code="E_EMPTY_DATASET",
            message="该数据集尚未入库任何会话，请先完成导入提交",
            status_code=400,
        )

    est = estimate_job(
        db,
        JobEstimateRequest(
            dataset_id=dataset.id,
            prompt_version=payload.prompt_version,
            budget_cap=payload.budget_cap,
            provider=payload.provider,
            max_stage=payload.max_stage,
            template=payload.template,
        ),
    )

    routing = get_model_routing(db)
    clustering_cfg = get_clustering_config(db)
    provider = payload.provider or routing.provider

    job_id = f"job_{uuid.uuid4().hex[:12]}"
    job_name = payload.name or f"{dataset.name} · 分析"

    job = Job(
        id=job_id,
        dataset_id=dataset.id,
        name=job_name,
        config={
            "prompt_version": payload.prompt_version,
            "concurrency": payload.concurrency,
            "template": payload.template,
            "provider": provider,
            "max_stage": payload.max_stage,
            "clustering": clustering_cfg.model_dump(),
        },
        status="pending",
        stage_current="redact",
        cost_estimated=est.cost,
        cost_spent=0.0,
        budget_cap=payload.budget_cap,
    )
    db.add(job)
    for stage_def in PIPELINE_STAGES:
        db.add(
            JobStage(
                id=f"js_{uuid.uuid4().hex[:12]}",
                job_id=job_id,
                stage_key=stage_def.key,
                status="pending",
                total=conv_count if stage_def.key in ("redact", "label") else 0,
                done=0,
                failed=0,
                cost_spent=0.0,
                attempts=0,
            )
        )
    db.commit()

    await enqueue_job(job_id)
    return JobCreateResponse(job_id=job_id, status="pending")


def list_all_jobs(db: Session) -> JobListResponse:
    """获取全部任务列表（按创建时间倒序）。"""
    rows = list(db.scalars(select(Job).order_by(Job.created_at.desc())).all())
    ds_names = {d.id: d.name for d in db.scalars(select(Dataset)).all()}
    job_ids = [j.id for j in rows]
    label_stages: dict[str, JobStage] = {}
    stage_spans: dict[str, list[tuple[object, object]]] = {}
    outcome_counts: dict[str, dict[str, int]] = {}
    if job_ids:
        for st in db.scalars(
            select(JobStage).where(JobStage.job_id.in_(job_ids))
        ).all():
            if st.stage_key == "label":
                label_stages[st.job_id] = st
            if st.started_at and st.finished_at:
                stage_spans.setdefault(st.job_id, []).append((st.started_at, st.finished_at))

        for jid, outcome, cnt in db.execute(
            select(Label.job_id, Label.outcome, func.count())
            .where(Label.job_id.in_(job_ids))
            .group_by(Label.job_id, Label.outcome)
        ).all():
            bucket = outcome_counts.setdefault(jid, {"total": 0, "failed": 0, "partial": 0})
            n = int(cnt)
            bucket["total"] += n
            if outcome == "失败":
                bucket["failed"] += n
            elif outcome == "部分成功":
                bucket["partial"] += n

    items: list[JobSummary] = []
    for job in rows:
        label_stage = label_stages.get(job.id)
        oc = outcome_counts.get(job.id)
        fail_rate = (
            compute_failure_rate(oc["failed"], oc["partial"], oc["total"])
            if (oc and oc["total"] > 0)
            else None
        )
        duration_sec: int | None = None
        if job.started_at and job.finished_at:
            diff = (job.finished_at - job.started_at).total_seconds()
            if diff >= 0:
                duration_sec = max(1, int(round(diff)))
        elif job.id in stage_spans:
            starts = [s for s, _ in stage_spans[job.id]]
            ends = [e for _, e in stage_spans[job.id]]
            if starts and ends:
                diff = (max(ends) - min(starts)).total_seconds()  # type: ignore[operator]
                if diff >= 0:
                    duration_sec = max(1, int(round(diff)))

        items.append(
            JobSummary(
                id=job.id,
                dataset_id=job.dataset_id,
                dataset_name=ds_names.get(job.dataset_id, job.dataset_id),
                name=job.name,
                status=job.status,
                stage_current=job.stage_current,
                is_demo=job.is_demo,
                cost_estimated=job.cost_estimated,
                cost_spent=job.cost_spent,
                budget_cap=job.budget_cap,
                total_conversations=label_stage.total if label_stage else 0,
                done_conversations=label_stage.done if label_stage else 0,
                failed_conversations=label_stage.failed if label_stage else 0,
                failure_rate=fail_rate,
                duration_sec=duration_sec,
                created_at=job.created_at,
                started_at=job.started_at,
                finished_at=job.finished_at,
            )
        )
    return JobListResponse(items=items, total=len(items))


def get_job_detail(db: Session, job_id: str) -> JobDetailResponse:
    """获取单个任务详情与 7 阶段进度。"""
    job = _require_job(db, job_id)
    dataset = db.get(Dataset, job.dataset_id)
    stages_by_key = {
        s.stage_key: s
        for s in db.scalars(select(JobStage).where(JobStage.job_id == job_id)).all()
    }
    ordered_stages: Sequence[JobStageRead] = [
        JobStageRead(
            stage_key=s_def.key,
            label=STAGE_LABELS[s_def.key],
            status=stages_by_key[s_def.key].status if s_def.key in stages_by_key else "pending",
            total=stages_by_key[s_def.key].total if s_def.key in stages_by_key else 0,
            done=stages_by_key[s_def.key].done if s_def.key in stages_by_key else 0,
            failed=stages_by_key[s_def.key].failed if s_def.key in stages_by_key else 0,
            cost_spent=stages_by_key[s_def.key].cost_spent if s_def.key in stages_by_key else 0.0,
            attempts=stages_by_key[s_def.key].attempts if s_def.key in stages_by_key else 0,
            last_error=stages_by_key[s_def.key].last_error if s_def.key in stages_by_key else None,
            started_at=stages_by_key[s_def.key].started_at if s_def.key in stages_by_key else None,
            finished_at=(
                stages_by_key[s_def.key].finished_at if s_def.key in stages_by_key else None
            ),
        )
        for s_def in PIPELINE_STAGES
    ]
    return JobDetailResponse(
        id=job.id,
        dataset_id=job.dataset_id,
        dataset_name=dataset.name if dataset else job.dataset_id,
        name=job.name,
        status=job.status,
        stage_current=job.stage_current,
        is_demo=job.is_demo,
        cost_estimated=job.cost_estimated,
        cost_spent=job.cost_spent,
        budget_cap=job.budget_cap,
        eta_sec=None,
        config=job.config or {},
        error=job.error,
        stages=list(ordered_stages),
        recent_logs=progress_tracker.get_logs(job_id),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


async def resume_job(
    db: Session,
    job_id: str,
    budget_cap: float | None = None,
) -> JobActionResponse:
    """从断点续跑（支持提高预算上限后继续）。"""
    job = _require_job(db, job_id)
    ensure_job_writable(job)
    if job.status in ("succeeded", "running"):
        return JobActionResponse(job_id=job.id, status=job.status)

    if budget_cap is not None:
        if budget_cap <= job.cost_spent:
            raise AppError(
                code="E_BUDGET_TOO_LOW",
                message=f"新预算上限必须高于已用成本 ¥{job.cost_spent:.2f}",
                status_code=400,
            )
        job.budget_cap = budget_cap

    job.status = "pending"
    job.cancel_requested = False
    job.error = None
    db.add(job)
    # 若之前因暂停/中断导致 stage 停在 running/paused/canceled，置回 pending 以便 runner 续跑
    for st in db.scalars(select(JobStage).where(JobStage.job_id == job_id)).all():
        if st.status in ("running", "paused", "canceled", "failed"):
            st.status = "pending"
            db.add(st)
    for lt in db.scalars(
        select(LabelTask).where(LabelTask.job_id == job_id, LabelTask.status == "running")
    ).all():
        lt.status = "pending"
        db.add(lt)
    db.commit()

    await enqueue_job(job.id)
    return JobActionResponse(job_id=job.id, status="pending")


def cancel_job(db: Session, job_id: str) -> JobActionResponse:
    """请求取消任务，已完成部分保留。"""
    job = _require_job(db, job_id)
    ensure_job_writable(job)
    if job.status in ("succeeded", "canceled"):
        return JobActionResponse(job_id=job.id, status=job.status)

    job.cancel_requested = True
    if job.status in ("pending", "paused_budget", "failed"):
        job.status = "canceled"
    db.add(job)
    db.commit()
    return JobActionResponse(job_id=job.id, status=job.status)
