"""异步流水线状态机与断点续跑调度器（支持进程重启恢复、并发限流、预算守卫与取消）。"""

import asyncio
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, exists, func, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, sessionmaker

from app.analysis.clustering import run_hdbscan_clustering
from app.analysis.embedding import (
    decode_vector,
    embed_texts_with_cache,
    format_text_for_embedding,
    resolve_embedding_backend,
    text_hash_for_embedding,
)
from app.analysis.labeling import label_single_conversation
from app.analysis.naming import (
    ClusterNamingInput,
    aggregate_l2_categories,
    name_l1_clusters_in_batches,
)
from app.analysis.opportunities import (
    OpportunityCandidateInput,
    generate_opportunity_cards,
)
from app.analysis.scoring import compute_opportunity_score, materialize_cluster_stats
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.export.opportunity_md import render_opportunity_markdown
from app.jobs.budget import BudgetGuard
from app.jobs.evalcases_actions import register_evalgen_executor
from app.jobs.evalcases_service import (
    execute_evalcases_generation,
    run_evalcases_generation_for_job,
)
from app.jobs.progress import progress_tracker
from app.jobs.queue import enqueue_job, job_queue
from app.jobs.stages import PIPELINE_STAGES, STAGE_KEYS
from app.llm.cache import LLMCache
from app.llm.gateway import LLMGateway
from app.llm.interfaces import LLMProvider, StructuredOutputError
from app.llm.prompts.loader import load_prompt
from app.llm.providers.mock import MockLLMProvider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider
from app.llm.retry import AdaptiveConcurrency, TokenBucketRateLimiter
from app.models.analysis import Cluster, ClusterMember, ClusterStat, Embedding, Opportunity
from app.models.dataset import Conversation, Message, RedactionStat
from app.models.job import Job, JobStage, Label, LabelTask, LLMCall
from app.privacy.settings_service import (
    get_clustering_config,
    get_model_routing,
    get_pricing,
    get_scoring_settings,
)
from app.query.clusters import compute_effective_state
from app.schemas.opportunities import OpportunityEvidenceRef
from app.schemas.privacy import ClusteringConfig

GatewayFactory = Callable[[Session, Job], LLMGateway]


def _default_gateway_factory(db: Session, job: Job) -> LLMGateway:
    routing = get_model_routing(db)
    pricing = get_pricing(db)
    cfg = job.config or {}

    provider_name = str(cfg.get("provider") or routing.provider or "mock")
    provider: LLMProvider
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
    return LLMGateway(
        provider=provider,
        routing=routing,
        pricing=pricing,
        cache=LLMCache(cache_db),
        session_factory=SessionLocal,
        rate_limiter=TokenBucketRateLimiter(routing.requests_per_minute),
        concurrency=AdaptiveConcurrency(max_concurrency=concurrency_limit),
    )


class JobRunner:
    """进程内异步任务调度器，断点续跑粒度为 job_stages + label_tasks。"""

    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        gateway_factory: GatewayFactory | None = None,
        worker_id: str | None = None,
        queue: asyncio.Queue[str] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.gateway_factory = gateway_factory or _default_gateway_factory
        self.worker_id = worker_id or f"worker_{uuid.uuid4().hex[:8]}"
        self._queue: asyncio.Queue[str] = queue if queue is not None else job_queue
        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._loop_task: asyncio.Task[None] | None = None
        self._stopped = False

    async def start(self) -> None:
        """启动后台调度循环，并恢复上次中断的 running/pending 任务。"""
        self._stopped = False
        recovered_ids = self.recover_interrupted_jobs()
        for jid in recovered_ids:
            await self._queue.put(jid)
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._dispatch_loop(), name="jianwei-job-runner")

    async def stop(self) -> None:
        """优雅停止调度器。"""
        self._stopped = True
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        for task in list(self._active_tasks.values()):
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._active_tasks.clear()

    async def enqueue(self, job_id: str) -> None:
        """将任务加入异步执行队列。"""
        if self._queue is job_queue:
            await enqueue_job(job_id)
        else:
            await self._queue.put(job_id)

    def _reset_orphan_succeeded_tasks(self, db: Session, job_id: str | None = None) -> int:
        """重置 status='succeeded' 但 labels 表缺失对应记录的孤儿任务（保障异常恢复一致性）。"""
        label_exists = exists(
            select(Label.id).where(
                Label.job_id == LabelTask.job_id,
                Label.conversation_id == LabelTask.conversation_id,
            )
        )
        stmt = (
            update(LabelTask)
            .where(LabelTask.status == "succeeded", ~label_exists)
            .values(status="pending", updated_at=datetime.now(UTC))
        )
        if job_id is not None:
            stmt = stmt.where(LabelTask.job_id == job_id)
        res = db.execute(stmt)
        return int(res.rowcount or 0)

    def recover_interrupted_jobs(self) -> list[str]:
        """进程重启后重置中断的 running 与孤儿 succeeded 任务为 pending，并返回待续跑 job_id。"""
        with self.session_factory() as db:
            db.execute(
                update(LabelTask)
                .where(LabelTask.status == "running")
                .values(status="pending", updated_at=datetime.now(UTC))
            )
            self._reset_orphan_succeeded_tasks(db)
            db.execute(
                update(Job)
                .where(Job.status == "running")
                .values(status="pending", claimed_by=None)
            )
            db.commit()

            pending_jobs = list(
                db.scalars(
                    select(Job.id)
                    .where(Job.status == "pending")
                    .order_by(Job.created_at.asc())
                ).all()
            )
            return pending_jobs

    async def _dispatch_loop(self) -> None:
        while not self._stopped:
            try:
                job_id = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except TimeoutError:
                continue
            except asyncio.CancelledError:
                break

            if job_id in self._active_tasks and not self._active_tasks[job_id].done():
                continue
            task = asyncio.create_task(self._run_guarded(job_id), name=f"job-{job_id}")
            self._active_tasks[job_id] = task

    async def _run_guarded(self, job_id: str) -> None:
        try:
            await self.run_job(job_id)
        finally:
            self._active_tasks.pop(job_id, None)

    async def run_job(self, job_id: str) -> str:
        """执行或续跑指定任务，返回最终状态。"""
        t_start = time.perf_counter()
        with self.session_factory() as db:
            # 原子声明任务所有权（预留 WORKER_MODE=standalone 扩展）
            claimed = db.execute(
                update(Job)
                .where(Job.id == job_id, Job.status.in_(["pending", "failed", "paused_budget"]))
                .values(
                    status="running",
                    claimed_by=self.worker_id,
                    cancel_requested=False,
                    started_at=func.coalesce(Job.started_at, datetime.now(UTC)),
                )
            )
            db.commit()
            if claimed.rowcount == 0:
                existing = db.get(Job, job_id)
                return existing.status if existing else "missing"

            job = db.get(Job, job_id)
            assert job is not None
            self._ensure_job_stages(db, job)
            cfg_obj = job.config or {}
            max_stage = str(cfg_obj.get("max_stage") or "label")
            template = str(cfg_obj.get("template") or "full_report")

        max_order = next((s.order for s in PIPELINE_STAGES if s.key == max_stage), 2)
        final_status = "succeeded"

        try:
            for stage_def in PIPELINE_STAGES:
                if self._is_cancel_requested(job_id):
                    final_status = "canceled"
                    break

                if stage_def.order > max_order:
                    self._mark_stage_skipped(job_id, stage_def.key)
                    continue

                if template == "eval_only" and stage_def.key == "score":
                    self._mark_stage_skipped(job_id, stage_def.key)
                    continue

                if self._is_stage_succeeded(job_id, stage_def.key):
                    continue

                if stage_def.key == "redact":
                    await self._run_redact_stage(job_id)
                elif stage_def.key == "label":
                    outcome = await self._run_label_stage(job_id)
                    if outcome in ("canceled", "paused_budget"):
                        final_status = outcome
                        break
                elif stage_def.key == "embed":
                    await self._run_embed_stage(job_id)
                elif stage_def.key == "cluster":
                    await self._run_cluster_stage(job_id)
                elif stage_def.key == "name":
                    outcome = await self._run_name_stage(job_id)
                    if outcome in ("canceled", "paused_budget"):
                        final_status = outcome
                        break
                elif stage_def.key == "score":
                    outcome = await self._run_score_stage(job_id)
                    if outcome in ("canceled", "paused_budget"):
                        final_status = outcome
                        break
                elif stage_def.key == "evalgen":
                    outcome = await self._run_evalgen_stage(job_id)
                    if outcome in ("canceled", "paused_budget"):
                        final_status = outcome
                        break
                else:
                    self._mark_stage_skipped(job_id, stage_def.key)
        except Exception as exc:
            final_status = "failed"
            with self.session_factory() as db:
                job = db.get(Job, job_id)
                if job is not None:
                    job.status = "failed"
                    job.claimed_by = None
                    job.error = {"message": str(exc)}
                    db.add(job)
                    db.commit()
            await progress_tracker.emit_log(job_id, level="error", message=f"任务异常中断：{exc}")

        duration_sec = int(round(time.perf_counter() - t_start))
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            if job is not None:
                job.status = final_status
                job.claimed_by = None
                if final_status == "succeeded":
                    job.finished_at = datetime.now(UTC)
                db.add(job)
                db.commit()

        await progress_tracker.emit_done(job_id, status=final_status, duration_sec=duration_sec)
        return final_status

    def _ensure_job_stages(self, db: Session, job: Job) -> None:
        existing = set(
            db.scalars(select(JobStage.stage_key).where(JobStage.job_id == job.id)).all()
        )
        for s in PIPELINE_STAGES:
            if s.key not in existing:
                db.add(
                    JobStage(
                        id=f"js_{uuid.uuid4().hex[:12]}",
                        job_id=job.id,
                        stage_key=s.key,
                        status="pending",
                        total=0,
                        done=0,
                        failed=0,
                        cost_spent=0.0,
                        attempts=0,
                    )
                )
        db.commit()

    def _is_stage_succeeded(self, job_id: str, stage_key: str) -> bool:
        with self.session_factory() as db:
            stage = db.scalar(
                select(JobStage).where(
                    JobStage.job_id == job_id,
                    JobStage.stage_key == stage_key,
                )
            )
            return stage is not None and stage.status == "succeeded"

    def _mark_stage_skipped(self, job_id: str, stage_key: str) -> None:
        with self.session_factory() as db:
            stage = db.scalar(
                select(JobStage).where(
                    JobStage.job_id == job_id,
                    JobStage.stage_key == stage_key,
                )
            )
            if stage is not None and stage.status == "pending":
                stage.status = "skipped"
                db.add(stage)
                db.commit()

    def _is_cancel_requested(self, job_id: str) -> bool:
        with self.session_factory() as db:
            return bool(
                db.scalar(select(Job.cancel_requested).where(Job.id == job_id))
            )

    async def _run_redact_stage(self, job_id: str) -> None:
        """阶段 1：核验导入脱敏已完成并回填统计（不做重复脱敏）。"""
        now = datetime.now(UTC)
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            assert job is not None
            job.stage_current = "redact"
            conv_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(Conversation)
                    .where(Conversation.dataset_id == job.dataset_id)
                )
                or 0
            )
            hits_total = int(
                db.scalar(
                    select(func.coalesce(func.sum(RedactionStat.hit_count), 0)).where(
                        RedactionStat.dataset_id == job.dataset_id
                    )
                )
                or 0
            )
            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "redact")
            )
            assert stage is not None
            stage.status = "succeeded"
            stage.total = conv_count
            stage.done = conv_count
            stage.attempts += 1
            stage.started_at = stage.started_at or now
            stage.finished_at = now
            db.add_all([job, stage])
            db.commit()

        await progress_tracker.emit_stage(
            job_id,
            stage="redact",
            status="succeeded",
            done=conv_count,
            total=conv_count,
            failed=0,
            eta_sec=0,
        )
        await progress_tracker.emit_log(
            job_id,
            level="info",
            message=f"脱敏核验完成：{conv_count} 条会话已脱敏（共替换 {hits_total} 处敏感信息）",
        )

    async def _run_label_stage(self, job_id: str) -> str:
        """阶段 2：并发打标（unit 级断点续跑 + 预算守卫 + 取消检查）。"""
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            assert job is not None
            job.stage_current = "label"
            cfg = job.config or {}
            prompt_ver = str(cfg.get("prompt_version") or "v0.3")
            prompt_template = load_prompt("label", prompt_ver)
            concurrency_limit = int(cfg.get("concurrency") or 16)
            budget_guard = BudgetGuard(job.budget_cap, initial_spent=job.cost_spent)
            gateway = self.gateway_factory(db, job)
            # 启用网关审计缓冲（若有 session_factory），与 label/label_tasks 原子同事务批量落盘
            use_buffered_audit = bool(getattr(gateway, "session_factory", None) is not None)
            if use_buffered_audit and hasattr(gateway, "buffer_audit_calls"):
                gateway.buffer_audit_calls = True

            # 启动前自愈孤儿 succeeded 任务（labels 缺失则退回 pending）
            self._reset_orphan_succeeded_tasks(db, job_id)

            # 为尚未生成 label_tasks 的会话批量补建 work units（幂等）
            all_conv_ids = list(
                db.scalars(
                    select(Conversation.id)
                    .where(Conversation.dataset_id == job.dataset_id)
                    .order_by(Conversation.created_at.asc())
                ).all()
            )
            existing_cids = set(
                db.scalars(
                    select(LabelTask.conversation_id).where(LabelTask.job_id == job_id)
                ).all()
            )
            new_tasks: list[dict[str, Any]] = []
            now = datetime.now(UTC)
            for cid in all_conv_ids:
                if cid in existing_cids:
                    continue
                new_tasks.append(
                    {
                        "id": f"lt_{uuid.uuid4().hex[:14]}",
                        "job_id": job_id,
                        "conversation_id": cid,
                        "status": "pending",
                        "attempts": 0,
                        "prompt_version": prompt_template.full_version,
                        "input_hash": "",
                        "raw_response": None,
                        "error": None,
                        "latency_ms": None,
                        "tokens_in": 0,
                        "tokens_out": 0,
                        "cost": 0.0,
                        "created_at": now,
                        "updated_at": now,
                    }
                )
            for idx in range(0, len(new_tasks), 1000):
                db.execute(insert(LabelTask), new_tasks[idx : idx + 1000])

            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "label")
            )
            assert stage is not None
            stage.status = "running"
            stage.total = len(all_conv_ids)
            stage.attempts += 1
            stage.started_at = stage.started_at or now
            db.add_all([job, stage])
            db.commit()

            # 读取已完成/待执行统计（续跑时保留已完成进度）
            done_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(LabelTask)
                    .where(
                        LabelTask.job_id == job_id,
                        LabelTask.status.in_(["succeeded", "invalid", "failed"]),
                    )
                )
                or 0
            )
            failed_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(LabelTask)
                    .where(
                        LabelTask.job_id == job_id,
                        LabelTask.status.in_(["invalid", "failed"]),
                    )
                )
                or 0
            )
            pending_rows = list(
                db.execute(
                    select(LabelTask.id, LabelTask.conversation_id)
                    .where(LabelTask.job_id == job_id, LabelTask.status == "pending")
                    .order_by(LabelTask.id.asc())
                ).all()
            )
            total_units = len(all_conv_ids)

        await progress_tracker.emit_stage(
            job_id,
            stage="label",
            status="running",
            done=done_count,
            total=total_units,
            failed=failed_count,
            eta_sec=None,
        )

        if not pending_rows:
            return self._finalize_label_stage(
                job_id,
                done_count=done_count,
                total_units=total_units,
                failed_count=failed_count,
            )

        stop_reason: str | None = None
        db_lock = asyncio.Lock()
        sem = asyncio.Semaphore(concurrency_limit)
        emit_interval = 1 if total_units <= 100 else max(5, min(25, total_units // 40))
        invalid_evidence_count = 0
        t_stage_start = time.perf_counter()
        completed_this_run = 0
        last_cancel_check = 0.0
        cached_cancel = False

        # 零延迟事件循环微批队列（严格受 sem=concurrency_limit 约束，running 数永不超过并发上限）
        claim_waiters: list[tuple[str, asyncio.Future[bool]]] = []
        claim_flushing = False
        done_waiters: list[tuple[dict[str, Any], asyncio.Future[None]]] = []
        done_flushing = False

        def _flush_buffered_audits(db: Session) -> None:
            if use_buffered_audit and hasattr(gateway, "drain_buffered_calls"):
                audits = gateway.drain_buffered_calls()
                if audits:
                    db.execute(insert(LLMCall), audits)

        async def _claim_unit(task_id: str) -> bool:
            nonlocal stop_reason, claim_flushing, last_cancel_check, cached_cancel
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[bool] = loop.create_future()
            claim_waiters.append((task_id, fut))
            if not claim_flushing:
                claim_flushing = True
                await asyncio.sleep(0)
                batch = claim_waiters[:]
                claim_waiters.clear()
                claim_flushing = False
                try:
                    async with db_lock:
                        if stop_reason is not None:
                            for _, f in batch:
                                if not f.done():
                                    f.set_result(False)
                        else:
                            now_mono = time.monotonic()
                            with self.session_factory() as db:
                                if (now_mono - last_cancel_check) >= 0.25:
                                    cached_cancel = bool(
                                        db.scalar(
                                            select(Job.cancel_requested).where(Job.id == job_id)
                                        )
                                    )
                                    last_cancel_check = now_mono
                                if cached_cancel:
                                    stop_reason = "canceled"
                                    for _, f in batch:
                                        if not f.done():
                                            f.set_result(False)
                                else:
                                    batch_ids = [tid for tid, _ in batch]
                                    now_utc = datetime.now(UTC)
                                    claimed_ids = set(
                                        db.scalars(
                                            select(LabelTask.id).where(
                                                LabelTask.id.in_(batch_ids),
                                                LabelTask.status == "pending",
                                            )
                                        ).all()
                                    )
                                    if claimed_ids:
                                        db.execute(
                                            update(LabelTask)
                                            .where(
                                                LabelTask.id.in_(list(claimed_ids)),
                                                LabelTask.status == "pending",
                                            )
                                            .values(
                                                status="running",
                                                attempts=LabelTask.attempts + 1,
                                                updated_at=now_utc,
                                            )
                                        )
                                        db.commit()
                                    for tid, f in batch:
                                        if not f.done():
                                            f.set_result(tid in claimed_ids)
                except Exception as exc:
                    for _, f in batch:
                        if not f.done():
                            f.set_exception(exc)
            return await fut

        async def _commit_unit_result(item: dict[str, Any]) -> None:
            nonlocal done_flushing, done_count, failed_count
            nonlocal invalid_evidence_count, completed_this_run, stop_reason
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[None] = loop.create_future()
            done_waiters.append((item, fut))
            if not done_flushing:
                done_flushing = True
                await asyncio.sleep(0)
                batch = done_waiters[:]
                done_waiters.clear()
                done_flushing = False
                pending_logs: list[tuple[str, str]] = []
                should_emit = False
                try:
                    async with db_lock:
                        now_utc = datetime.now(UTC)
                        label_rows: list[dict[str, Any]] = []
                        task_updates: list[dict[str, Any]] = []
                        for payload, _ in batch:
                            kind = payload["kind"]
                            if kind == "ok":
                                lr = payload["label_res"]
                                label_rows.append(
                                    {
                                        "id": f"lbl_{uuid.uuid4().hex[:14]}",
                                        "job_id": job_id,
                                        "conversation_id": payload["conv_id"],
                                        "task_summary": lr.parsed.task_summary,
                                        "domain": lr.parsed.domain,
                                        "outcome": lr.parsed.outcome,
                                        "failure_types": lr.parsed.failure_types,
                                        "signals": lr.parsed.signals,
                                        "evidence": lr.parsed.evidence,
                                        "evidence_message_id": lr.evidence_message_id,
                                        "evidence_start": lr.evidence_start,
                                        "evidence_end": lr.evidence_end,
                                        "confidence": lr.parsed.confidence,
                                        "evidence_valid": lr.evidence_valid,
                                        "prompt_version": prompt_template.full_version,
                                        "created_at": now_utc,
                                    }
                                )
                                task_updates.append(
                                    {
                                        "id": payload["task_id"],
                                        "status": "succeeded",
                                        "input_hash": lr.input_hash,
                                        "raw_response": lr.raw_response,
                                        "latency_ms": payload["latency_ms"],
                                        "tokens_in": lr.usage.tokens_in,
                                        "tokens_out": lr.usage.tokens_out,
                                        "cost": lr.cost,
                                        "error": None,
                                        "updated_at": now_utc,
                                    }
                                )
                                b_check = budget_guard.add_cost(lr.cost)
                                done_count += 1
                                completed_this_run += 1
                                if not lr.evidence_valid:
                                    invalid_evidence_count += 1
                                if b_check.warn_90:
                                    pending_logs.append(
                                        (
                                            "warn",
                                            f"成本已达预算上限 90%（¥{b_check.spent:.2f}"
                                            f" / ¥{b_check.cap:.2f}）",
                                        )
                                    )
                                if b_check.exceeded and stop_reason is None:
                                    stop_reason = "paused_budget"
                                    pending_logs.append(
                                        (
                                            "warn",
                                            f"已超出预算上限 ¥{b_check.cap:.2f}，"
                                            "任务已自动暂停，提高预算后可继续",
                                        )
                                    )
                            elif kind == "invalid":
                                exc = payload["exc"]
                                unit_cost = float(exc.details.get("cost") or 0.0)
                                task_updates.append(
                                    {
                                        "id": payload["task_id"],
                                        "status": "invalid",
                                        "raw_response": exc.raw_response,
                                        "error": exc.message,
                                        "cost": unit_cost,
                                        "updated_at": now_utc,
                                    }
                                )
                                b_check = budget_guard.add_cost(unit_cost)
                                done_count += 1
                                failed_count += 1
                                completed_this_run += 1
                                pending_logs.append(
                                    (
                                        "warn",
                                        f"会话 {payload['conv_id']} 结构化校验未通过，"
                                        "已标记 invalid（不阻塞后续）",
                                    )
                                )
                                if b_check.exceeded and stop_reason is None:
                                    stop_reason = "paused_budget"
                            else:
                                exc = payload["exc"]
                                task_updates.append(
                                    {
                                        "id": payload["task_id"],
                                        "status": "failed",
                                        "error": str(exc)[:500],
                                        "updated_at": now_utc,
                                    }
                                )
                                done_count += 1
                                failed_count += 1
                                completed_this_run += 1

                            if done_count % emit_interval == 0 or done_count >= total_units:
                                should_emit = True

                        with self.session_factory() as db:
                            if label_rows:
                                stmt = sqlite_insert(Label).values(label_rows)
                                stmt = stmt.on_conflict_do_nothing(
                                    index_elements=["job_id", "conversation_id"]
                                )
                                db.execute(stmt)
                            if task_updates:
                                db.execute(update(LabelTask), task_updates)
                            _flush_buffered_audits(db)
                            db.execute(
                                update(JobStage)
                                .where(
                                    JobStage.job_id == job_id,
                                    JobStage.stage_key == "label",
                                )
                                .values(
                                    done=done_count,
                                    failed=failed_count,
                                    cost_spent=budget_guard.spent,
                                )
                            )
                            db.execute(
                                update(Job)
                                .where(Job.id == job_id)
                                .values(cost_spent=budget_guard.spent)
                            )
                            db.commit()

                    for lvl, msg in pending_logs:
                        await progress_tracker.emit_log(job_id, level=lvl, message=msg)
                    if should_emit:
                        elapsed = max(0.01, time.perf_counter() - t_stage_start)
                        remaining = max(0, total_units - done_count)
                        eta = (
                            int(round((elapsed / completed_this_run) * remaining))
                            if completed_this_run > 0
                            else None
                        )
                        await progress_tracker.emit_stage(
                            job_id,
                            stage="label",
                            status="running",
                            done=done_count,
                            total=total_units,
                            failed=failed_count,
                            eta_sec=eta,
                        )
                        await progress_tracker.emit_cost(
                            job_id,
                            spent=budget_guard.spent,
                            cap=budget_guard.budget_cap,
                        )
                    for _, f in batch:
                        if not f.done():
                            f.set_result(None)
                except Exception as exc:
                    for _, f in batch:
                        if not f.done():
                            f.set_exception(exc)
            await fut

        # 分批预加载消息，大幅降低 1 万条场景下的 SQLite 往返开销
        chunk_size = 500
        try:
            for chunk_start in range(0, len(pending_rows), chunk_size):
                if stop_reason is not None:
                    break
                chunk = pending_rows[chunk_start : chunk_start + chunk_size]
                chunk_cids = [cid for _, cid in chunk]
                msgs_by_conv: dict[str, list[Message]] = defaultdict(list)

                with self.session_factory() as db:
                    msgs = list(
                        db.scalars(
                            select(Message)
                            .where(Message.conversation_id.in_(chunk_cids))
                            .order_by(Message.conversation_id.asc(), Message.turn.asc())
                        ).all()
                    )
                    for m in msgs:
                        msgs_by_conv[m.conversation_id].append(m)

                async def _process_unit(
                    task_id: str,
                    conv_id: str,
                    conv_messages: list[Message],
                ) -> None:
                    async with sem:
                        if stop_reason is not None:
                            return
                        claimed = await _claim_unit(task_id)
                        if not claimed:
                            return

                        t_unit = time.perf_counter()
                        try:
                            label_res = await label_single_conversation(
                                conv_id,
                                conv_messages,
                                llm=gateway,
                                prompt_template=prompt_template,
                                model_role="cheap",
                                job_id=job_id,
                            )
                            unit_latency_ms = int((time.perf_counter() - t_unit) * 1000)
                            await _commit_unit_result(
                                {
                                    "kind": "ok",
                                    "task_id": task_id,
                                    "conv_id": conv_id,
                                    "label_res": label_res,
                                    "latency_ms": unit_latency_ms,
                                }
                            )
                        except StructuredOutputError as exc:
                            await _commit_unit_result(
                                {
                                    "kind": "invalid",
                                    "task_id": task_id,
                                    "conv_id": conv_id,
                                    "exc": exc,
                                }
                            )
                        except Exception as exc:
                            await _commit_unit_result(
                                {
                                    "kind": "error",
                                    "task_id": task_id,
                                    "conv_id": conv_id,
                                    "exc": exc,
                                }
                            )

                await asyncio.gather(
                    *[_process_unit(tid, cid, msgs_by_conv.get(cid, [])) for tid, cid in chunk]
                )
        finally:
            if use_buffered_audit and hasattr(gateway, "drain_buffered_calls"):
                leftover = gateway.drain_buffered_calls()
                if leftover:
                    with self.session_factory() as db:
                        db.execute(insert(LLMCall), leftover)
                        db.commit()

        if invalid_evidence_count > 0:
            await progress_tracker.emit_log(
                job_id,
                level="warn",
                message=(
                    f"{invalid_evidence_count} 条对话 evidence 校验未通过，"
                    "已保留标签并标注未定位"
                ),
            )

        if stop_reason in ("canceled", "paused_budget"):
            with self.session_factory() as db:
                db.execute(
                    update(JobStage)
                    .where(JobStage.job_id == job_id, JobStage.stage_key == "label")
                    .values(status="paused" if stop_reason == "paused_budget" else "canceled")
                )
                db.commit()
            await progress_tracker.emit_stage(
                job_id,
                stage="label",
                status="paused" if stop_reason == "paused_budget" else "canceled",
                done=done_count,
                total=total_units,
                failed=failed_count,
                eta_sec=None,
            )
            return stop_reason

        result = self._finalize_label_stage(
            job_id,
            done_count=done_count,
            total_units=total_units,
            failed_count=failed_count,
        )
        await progress_tracker.emit_stage(
            job_id,
            stage="label",
            status="succeeded",
            done=done_count,
            total=total_units,
            failed=failed_count,
            eta_sec=0,
        )
        await progress_tracker.emit_cost(
            job_id,
            spent=budget_guard.spent,
            cap=budget_guard.budget_cap,
        )
        return result

    def _finalize_label_stage(
        self,
        job_id: str,
        *,
        done_count: int,
        total_units: int,
        failed_count: int,
    ) -> str:
        with self.session_factory() as db:
            db.execute(
                update(JobStage)
                .where(JobStage.job_id == job_id, JobStage.stage_key == "label")
                .values(
                    status="succeeded",
                    done=done_count,
                    total=total_units,
                    failed=failed_count,
                    finished_at=datetime.now(UTC),
                )
            )
            db.commit()
        return "succeeded"

    def _resolve_clustering_config(self, db: Session, job: Job) -> ClusteringConfig:
        """读取并冻结写入 job.config['clustering']，确保同参数重跑可复现。"""
        cfg_dict = dict(job.config or {})
        raw_cluster = cfg_dict.get("clustering")
        if isinstance(raw_cluster, dict) and raw_cluster:
            return ClusteringConfig.model_validate(raw_cluster)
        resolved = get_clustering_config(db)
        cfg_dict["clustering"] = resolved.model_dump()
        job.config = cfg_dict
        db.add(job)
        return resolved

    async def _run_embed_stage(self, job_id: str) -> None:
        """阶段 3：读取已打标任务摘要并执行批量向量化（按 text_hash 复用 embeddings 缓存）。"""
        now = datetime.now(UTC)
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            assert job is not None
            c_cfg = self._resolve_clustering_config(db, job)
            job.stage_current = "embed"
            labels = list(
                db.scalars(
                    select(Label)
                    .where(Label.job_id == job_id)
                    .order_by(Label.conversation_id.asc())
                ).all()
            )
            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "embed")
            )
            assert stage is not None
            stage.status = "running"
            stage.total = len(labels)
            stage.attempts += 1
            stage.started_at = stage.started_at or now
            db.add_all([job, stage])
            db.commit()

        total = len(labels)
        await progress_tracker.emit_stage(
            job_id, stage="embed", status="running", done=0, total=total, failed=0, eta_sec=None
        )

        texts = [format_text_for_embedding(lb.task_summary, lb.domain) for lb in labels]

        def _do_embed() -> tuple[str, int, int, int, int]:
            with self.session_factory() as thread_db:
                res = embed_texts_with_cache(thread_db, texts, config=c_cfg)
                return res.model_name, res.dim, res.unique_count, res.cache_hits, res.computed_count

        model_name, dim, unique_cnt, cache_hits, computed_cnt = await asyncio.to_thread(_do_embed)

        with self.session_factory() as db:
            job = db.get(Job, job_id)
            if job is not None:
                cfg_dict = dict(job.config or {})
                cfg_dict["embedding_model"] = model_name
                cfg_dict["embedding_dim"] = dim
                job.config = cfg_dict
                db.add(job)
            db.execute(
                update(JobStage)
                .where(JobStage.job_id == job_id, JobStage.stage_key == "embed")
                .values(status="succeeded", done=total, total=total, finished_at=datetime.now(UTC))
            )
            db.commit()

        await progress_tracker.emit_stage(
            job_id, stage="embed", status="succeeded", done=total, total=total, failed=0, eta_sec=0
        )
        await progress_tracker.emit_log(
            job_id,
            level="info",
            message=(
                f"向量化完成（{model_name}）：去重 {unique_cnt} 条，"
                f"复用缓存 {cache_hits} 条，新计算 {computed_cnt} 条"
            ),
        )

    async def _run_cluster_stage(self, job_id: str) -> None:
        """阶段 4：执行确定性 HDBSCAN 密度聚类（N>3000 自动降维），写入 L1 簇与成员表。"""
        import numpy as np

        now = datetime.now(UTC)
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            assert job is not None
            c_cfg = self._resolve_clustering_config(db, job)
            job.stage_current = "cluster"
            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "cluster")
            )
            assert stage is not None
            stage.status = "running"
            stage.attempts += 1
            stage.started_at = stage.started_at or now

            # 幂等清理未完成阶段可能残留的机器簇结果
            db.execute(delete(ClusterStat).where(ClusterStat.job_id == job_id))
            db.execute(delete(ClusterMember).where(ClusterMember.job_id == job_id))
            db.execute(delete(Cluster).where(Cluster.job_id == job_id))

            labels = list(
                db.scalars(
                    select(Label)
                    .where(Label.job_id == job_id)
                    .order_by(Label.conversation_id.asc())
                ).all()
            )
            total = len(labels)
            stage.total = total
            db.add_all([job, stage])
            db.commit()

            cfg_dict = dict(job.config or {})
            model_name = str(
                cfg_dict.get("embedding_model") or resolve_embedding_backend(c_cfg).model_name
            )
            conv_hashes = [
                (
                    lb.conversation_id,
                    text_hash_for_embedding(format_text_for_embedding(lb.task_summary, lb.domain)),
                )
                for lb in labels
            ]
            unique_hashes = list({h for _, h in conv_hashes})
            vec_by_hash: dict[str, np.ndarray] = {}
            for start in range(0, len(unique_hashes), 800):
                chunk_h = unique_hashes[start : start + 800]
                for row in db.scalars(
                    select(Embedding).where(
                        Embedding.model == model_name,
                        Embedding.text_hash.in_(chunk_h),
                    )
                ).all():
                    vec_by_hash[row.text_hash] = decode_vector(row.vector, row.dim)

        await progress_tracker.emit_stage(
            job_id, stage="cluster", status="running", done=0, total=total, failed=0, eta_sec=None
        )

        if conv_hashes:
            dim = int(next(iter(vec_by_hash.values())).shape[0]) if vec_by_hash else 256
            conv_ids = [cid for cid, _ in conv_hashes]
            mat = np.vstack(
                [
                    vec_by_hash.get(th, np.zeros(dim, dtype=np.float32))
                    for _, th in conv_hashes
                ]
            ).astype(np.float32)

            cluster_res = await asyncio.to_thread(
                run_hdbscan_clustering,
                conv_ids,
                mat,
                config=c_cfg,
            )
        else:
            from app.analysis.clustering import ClusteringResult

            cluster_res = ClusteringResult(
                groups=[],
                reduced_used=False,
                effective_min_cluster_size=c_cfg.min_cluster_size_floor,
                effective_min_samples=c_cfg.min_samples,
            )

        with self.session_factory() as db:
            cluster_rows: list[Cluster] = []
            member_rows: list[ClusterMember] = []
            sample_map: dict[str, list[str]] = {}
            outlier_cids: list[str] = []

            for idx, grp in enumerate(cluster_res.groups):
                cid = f"{job_id}_{grp.temp_id}"
                sample_map[cid] = grp.sample_ids
                if grp.is_outlier:
                    outlier_cids.append(cid)
                cluster_rows.append(
                    Cluster(
                        id=cid,
                        job_id=job_id,
                        level=1,
                        parent_id=None,
                        label="未归类长尾" if grp.is_outlier else f"簇 {idx + 1}",
                        description="",
                    )
                )
                for member_cid in grp.member_ids:
                    member_rows.append(
                        ClusterMember(
                            id=f"cm_{uuid.uuid4().hex[:14]}",
                            job_id=job_id,
                            cluster_id=cid,
                            conversation_id=member_cid,
                            membership_prob=grp.member_probs.get(member_cid, 1.0),
                            is_outlier=grp.is_outlier,
                        )
                    )

            if cluster_rows:
                db.add_all(cluster_rows)
                db.flush()
            for start in range(0, len(member_rows), 1000):
                db.execute(
                    insert(ClusterMember),
                    [
                        {
                            "id": m.id,
                            "job_id": m.job_id,
                            "cluster_id": m.cluster_id,
                            "conversation_id": m.conversation_id,
                            "membership_prob": m.membership_prob,
                            "is_outlier": m.is_outlier,
                        }
                        for m in member_rows[start : start + 1000]
                    ],
                )

            job = db.get(Job, job_id)
            if job is not None:
                cfg_dict = dict(job.config or {})
                cfg_dict["cluster_samples"] = sample_map
                cfg_dict["outlier_cluster_ids"] = outlier_cids
                cfg_dict["reduced_used"] = cluster_res.reduced_used
                job.config = cfg_dict
                db.add(job)

            db.execute(
                update(JobStage)
                .where(JobStage.job_id == job_id, JobStage.stage_key == "cluster")
                .values(status="succeeded", done=total, total=total, finished_at=datetime.now(UTC))
            )
            db.commit()

        await progress_tracker.emit_stage(
            job_id,
            stage="cluster",
            status="succeeded",
            done=total,
            total=total,
            failed=0,
            eta_sec=0,
        )
        await progress_tracker.emit_log(
            job_id,
            level="info",
            message=f"密度聚类完成：产出 {len(cluster_res.groups)} 个一级簇",
        )

    async def _run_name_stage(self, job_id: str) -> str:
        """阶段 5：批量命名 L1（8 簇×5 样本）→ L2 语义聚合 → 物化 cluster_stats。"""
        now = datetime.now(UTC)
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            assert job is not None
            c_cfg = self._resolve_clustering_config(db, job)
            job.stage_current = "name"
            budget_guard = BudgetGuard(budget_cap=job.budget_cap, initial_spent=job.cost_spent)

            l1_clusters = list(
                db.scalars(
                    select(Cluster).where(Cluster.job_id == job_id, Cluster.level == 1)
                ).all()
            )
            # 清理可能残留的 L2 簇（保证断点续跑幂等）
            db.execute(
                update(Cluster)
                .where(Cluster.job_id == job_id, Cluster.level == 1)
                .values(parent_id=None)
            )
            db.execute(delete(Cluster).where(Cluster.job_id == job_id, Cluster.level == 2))

            members = list(
                db.scalars(select(ClusterMember).where(ClusterMember.job_id == job_id)).all()
            )
            labels = list(
                db.scalars(select(Label).where(Label.job_id == job_id)).all()
            )
            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "name")
            )
            assert stage is not None
            stage.status = "running"
            stage.total = len(l1_clusters)
            stage.attempts += 1
            stage.started_at = stage.started_at or now
            db.add_all([job, stage])
            db.commit()

            gateway = self.gateway_factory(db, job)
            cfg_dict = dict(job.config or {})
            sample_map: dict[str, list[str]] = dict(cfg_dict.get("cluster_samples") or {})

        labels_by_conv = {lb.conversation_id: lb for lb in labels}
        members_by_cluster: dict[str, list[str]] = defaultdict(list)
        outlier_flags: dict[str, bool] = {}
        for m in members:
            members_by_cluster[m.cluster_id].append(m.conversation_id)
            outlier_flags[m.cluster_id] = outlier_flags.get(m.cluster_id, True) and m.is_outlier

        total_l1 = len(l1_clusters)
        await progress_tracker.emit_stage(
            job_id, stage="name", status="running", done=0, total=total_l1, failed=0, eta_sec=None
        )

        naming_inputs: list[ClusterNamingInput] = []
        for c in l1_clusters:
            c_members = members_by_cluster.get(c.id, [])
            sample_cids = sample_map.get(c.id) or c_members[:5]
            summaries = [
                labels_by_conv[cid].task_summary
                for cid in sample_cids
                if cid in labels_by_conv
            ]
            if not summaries:
                summaries = [
                    labels_by_conv[cid].task_summary
                    for cid in c_members[:5]
                    if cid in labels_by_conv
                ]
            naming_inputs.append(
                ClusterNamingInput(
                    cluster_id=c.id,
                    size=len(c_members),
                    is_outlier=outlier_flags.get(c.id, False),
                    sample_summaries=summaries,
                )
            )

        named_l1, cost_l1, calls_l1 = await name_l1_clusters_in_batches(
            naming_inputs,
            total_conversations=len(labels),
            llm=gateway,
            config=c_cfg,
            job_id=job_id,
        )
        l2_drafts, cost_l2, calls_l2 = await aggregate_l2_categories(
            named_l1,
            llm=gateway,
            config=c_cfg,
            job_id=job_id,
        )
        stage_cost = round(cost_l1 + cost_l2, 6)
        b_check = budget_guard.add_cost(stage_cost)

        with self.session_factory() as db:
            l2_rows: list[Cluster] = []
            l2_member_map: dict[str, list[str]] = {}
            l2_sample_map: dict[str, list[str]] = {}
            l1_to_l2: dict[str, str] = {}

            for idx, draft in enumerate(l2_drafts):
                l2_id = f"{job_id}_l2_{idx:03d}"
                l2_rows.append(
                    Cluster(
                        id=l2_id,
                        job_id=job_id,
                        level=2,
                        parent_id=None,
                        label=draft.name,
                        description=draft.rationale,
                    )
                )
                l2_cids: list[str] = []
                l2_samples: list[str] = []
                for child_id in draft.child_cluster_ids:
                    l1_to_l2[child_id] = l2_id
                    l2_cids.extend(members_by_cluster.get(child_id, []))
                    for scid in sample_map.get(child_id, [])[:2]:
                        if scid not in l2_samples and len(l2_samples) < 5:
                            l2_samples.append(scid)
                l2_member_map[l2_id] = l2_cids
                l2_sample_map[l2_id] = l2_samples or l2_cids[:5]

            if l2_rows:
                db.add_all(l2_rows)
                db.flush()

            for cid, info in named_l1.items():
                db.execute(
                    update(Cluster)
                    .where(Cluster.id == cid)
                    .values(
                        label=info.name,
                        description=info.description,
                        parent_id=l1_to_l2.get(cid),
                    )
                )

            all_member_map = {**members_by_cluster, **l2_member_map}
            all_sample_map = {**sample_map, **l2_sample_map}
            materialize_cluster_stats(
                db,
                job_id=job_id,
                cluster_member_ids=all_member_map,
                labels_by_conv=labels_by_conv,
                sample_ids_by_cluster=all_sample_map,
            )

            db.execute(
                update(JobStage)
                .where(JobStage.job_id == job_id, JobStage.stage_key == "name")
                .values(
                    status="succeeded",
                    done=total_l1,
                    total=total_l1,
                    cost_spent=stage_cost,
                    finished_at=datetime.now(UTC),
                )
            )
            db.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(cost_spent=budget_guard.spent)
            )
            db.commit()

        await progress_tracker.emit_cost(
            job_id, spent=budget_guard.spent, cap=budget_guard.budget_cap
        )
        await progress_tracker.emit_stage(
            job_id,
            stage="name",
            status="succeeded",
            done=total_l1,
            total=total_l1,
            failed=0,
            eta_sec=0,
        )
        await progress_tracker.emit_log(
            job_id,
            level="info",
            message=(
                f"命名与二级聚合完成：L1={total_l1} 簇，L2={len(l2_drafts)} 大类"
                f"（LLM 调用 {calls_l1 + calls_l2} 次）"
            ),
        )
        if b_check.exceeded:
            return "paused_budget"
        return "succeeded"

    async def _run_score_stage(self, job_id: str) -> str:
        """阶段 6：按团队默认口径计算四维机会分、批量生成 Top 15 改进机会卡片并落库。"""
        now = datetime.now(UTC)
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            assert job is not None
            job.stage_current = "score"
            budget_guard = BudgetGuard(budget_cap=job.budget_cap, initial_spent=job.cost_spent)
            scoring_cfg = get_scoring_settings(db)

            # 清理残留的机会卡片（保证阶段重跑幂等）
            db.execute(delete(Opportunity).where(Opportunity.job_id == job_id))

            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == job_id, JobStage.stage_key == "score")
            )
            assert stage is not None
            stage.status = "running"
            stage.attempts += 1
            stage.started_at = stage.started_at or now
            db.add_all([job, stage])
            db.commit()

            gateway = self.gateway_factory(db, job)

            # 严格基于有效簇树（叠加 cluster_overrides 后）排序，禁止噪声/长尾/已排除簇霸榜
            eff_state = compute_effective_state(db, job_id, include_excluded=False)
            l2_map = {g.id: g for g in eff_state.response.level2}
            l1_clusters = [
                node for node in eff_state.all_nodes_by_id.values() if node.level == 1
            ]

            active_prof = next(
                (p for p in scoring_cfg.profiles if p.name == scoring_cfg.active_profile),
                scoring_cfg.profiles[0] if scoring_cfg.profiles else None,
            )
            w1 = active_prof.w1 if active_prof else 1.0
            w2 = active_prof.w2 if active_prof else 1.0
            w3 = active_prof.w3 if active_prof else 1.0
            w4 = active_prof.w4 if active_prof else 1.0

            scored_candidates: list[
                tuple[float, Any, float, float, str | None]
            ] = []
            for c in l1_clusters:
                if c.excluded or c.is_outlier or c.is_other:
                    continue
                if c.size <= 0 or c.failure_rate <= 0:
                    continue
                parent = l2_map.get(c.parent_id or "")
                parent_label = parent.label if parent else None
                vw = float(
                    scoring_cfg.category_value_weights.get(
                        parent_label or "", c.value_weight or 3.0
                    )
                )
                dsat_coeff = round(min(2.0, 1.0 + max(0.0, c.dsat_rate)), 6)
                sc = compute_opportunity_score(
                    share=c.share,
                    failure_rate=c.failure_rate,
                    value_weight=vw,
                    dsat_coeff=dsat_coeff,
                    w1=w1,
                    w2=w2,
                    w3=w3,
                    w4=w4,
                )
                scored_candidates.append((sc, c, vw, dsat_coeff, parent_label))

            scored_candidates.sort(key=lambda item: (-item[0], -item[1].size, item[1].id))
            top_candidates = scored_candidates[:15]

            # 预加载候选证据样本（优先从有效簇成员集合读取，保证合并/移动后一致）
            ev_cids: list[str] = []
            members_by_cluster: dict[str, list[str]] = {
                item[1].id: list(eff_state.members_by_cluster.get(item[1].id, []))
                for item in top_candidates
            }
            if top_candidates:
                all_m_ids = list({cid for c_list in members_by_cluster.values() for cid in c_list})
                label_by_cid: dict[str, Label] = {}
                conv_src: dict[str, str] = {}
                for start in range(0, len(all_m_ids), 800):
                    chunk = all_m_ids[start : start + 800]
                    for lb in db.scalars(
                        select(Label).where(
                            Label.job_id == job_id,
                            Label.conversation_id.in_(chunk),
                        )
                    ).all():
                        label_by_cid[lb.conversation_id] = lb
                    for cv in db.scalars(
                        select(Conversation).where(Conversation.id.in_(chunk))
                    ).all():
                        conv_src[cv.id] = cv.source_id
            else:
                label_by_cid = {}
                conv_src = {}
                ev_cids = []

        total_top = len(top_candidates)
        await progress_tracker.emit_stage(
            job_id,
            stage="score",
            status="running",
            done=0,
            total=total_top,
            failed=0,
            eta_sec=None,
        )

        if not top_candidates:
            with self.session_factory() as db:
                db.execute(
                    update(JobStage)
                    .where(JobStage.job_id == job_id, JobStage.stage_key == "score")
                    .values(
                        status="succeeded",
                        done=0,
                        total=0,
                        finished_at=datetime.now(UTC),
                    )
                )
                db.commit()
            await progress_tracker.emit_stage(
                job_id, stage="score", status="succeeded", done=0, total=0, failed=0, eta_sec=0
            )
            await progress_tracker.emit_log(
                job_id, level="info", message="未检测到存在失败样本的候选意图簇，机会列表为空"
            )
            return "succeeded"

        gen_inputs: list[OpportunityCandidateInput] = []
        ev_refs_by_cluster: dict[str, list[OpportunityEvidenceRef]] = {}

        for _, c, _vw, _dsat_c, parent_label in top_candidates:
            c_members = members_by_cluster.get(c.id, [])
            # 优先挑选失败 / 部分成功且有完整摘要的会话作为证据引用
            ordered_cids = sorted(
                c_members,
                key=lambda cid: (
                    0
                    if (cid in label_by_cid and label_by_cid[cid].outcome == "失败")
                    else (
                        1
                        if (cid in label_by_cid and label_by_cid[cid].outcome == "部分成功")
                        else 2
                    ),
                    cid,
                ),
            )
            picked_ids = (ordered_cids or list(c.sample_conversation_ids or []))[:3]
            refs: list[OpportunityEvidenceRef] = []
            sample_summaries: list[str] = []
            for cid in picked_ids:
                lb = label_by_cid.get(cid)
                if lb is None:
                    continue
                sample_summaries.append(lb.task_summary)
                refs.append(
                    OpportunityEvidenceRef(
                        conversation_id=cid,
                        source_id=conv_src.get(cid, cid),
                        task_summary=lb.task_summary,
                        outcome=lb.outcome,
                        evidence=lb.evidence,
                    )
                )
            ev_refs_by_cluster[c.id] = refs

            top_fails = sorted(
                (c.failure_breakdown or {}).keys(),
                key=lambda k: -(c.failure_breakdown or {}).get(k, 0),
            )[:3]
            gen_inputs.append(
                OpportunityCandidateInput(
                    cluster_id=c.id,
                    cluster_label=c.label,
                    parent_label=parent_label,
                    size=c.size,
                    share=c.share,
                    failure_rate=c.failure_rate,
                    dsat_rate=c.dsat_rate,
                    top_failure_types=top_fails,
                    samples=sample_summaries,
                )
            )

        cards_map, stage_cost = await generate_opportunity_cards(
            gen_inputs,
            llm=gateway,
            job_id=job_id,
        )
        b_check = budget_guard.add_cost(stage_cost)

        opp_rows: list[Opportunity] = []
        for rank_idx, (sc, c, vw, dsat_coeff, _parent) in enumerate(top_candidates, start=1):
            card = cards_map[c.id]
            refs = ev_refs_by_cluster.get(c.id, [])
            ev_cids = [r.conversation_id for r in refs]
            md = render_opportunity_markdown(
                rank=rank_idx,
                title=card.title,
                cluster_id=c.id,
                cluster_label=c.label,
                job_id=job_id,
                size=c.size,
                share=c.share,
                failure_rate=c.failure_rate,
                value_weight=vw,
                dsat_coeff=dsat_coeff,
                score=sc,
                problem=card.problem,
                suggestions=card.suggestions,
                evidences=refs,
            )
            opp_rows.append(
                Opportunity(
                    id=f"opp_{uuid.uuid4().hex[:12]}",
                    job_id=job_id,
                    cluster_id=c.id,
                    title=card.title,
                    problem=card.problem,
                    suggestion=card.suggestions,
                    evidence_conversation_ids=ev_cids,
                    components={
                        "share": c.share,
                        "failure_rate": c.failure_rate,
                        "value_weight": vw,
                        "dsat_coeff": dsat_coeff,
                        "size": c.size,
                    },
                    score=sc,
                    rank=rank_idx,
                    status="pending",
                    card_md=md,
                )
            )

        with self.session_factory() as db:
            if opp_rows:
                db.add_all(opp_rows)
            db.execute(
                update(JobStage)
                .where(JobStage.job_id == job_id, JobStage.stage_key == "score")
                .values(
                    status="succeeded",
                    done=total_top,
                    total=total_top,
                    cost_spent=stage_cost,
                    finished_at=datetime.now(UTC),
                )
            )
            db.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(cost_spent=budget_guard.spent)
            )
            db.commit()

        await progress_tracker.emit_cost(
            job_id, spent=budget_guard.spent, cap=budget_guard.budget_cap
        )
        await progress_tracker.emit_stage(
            job_id,
            stage="score",
            status="succeeded",
            done=total_top,
            total=total_top,
            failed=0,
            eta_sec=0,
        )
        await progress_tracker.emit_log(
            job_id,
            level="info",
            message=f"机会评分与卡片生成完成：产出 {len(opp_rows)} 张候选需求卡",
        )
        if b_check.exceeded:
            return "paused_budget"
        return "succeeded"

    async def _run_evalgen_stage(self, job_id: str) -> str:
        """B7 第 7 阶段：从失败/部分成功簇提取输入与前序用户上下文，簇内去重并生成行为 Rubric。"""
        if self._is_stage_succeeded(job_id, "evalgen"):
            return "succeeded"

        await progress_tracker.emit_log(
            job_id, level="info", message="开始抽取失败会话并生成回归评测用例"
        )
        with self.session_factory() as db:
            job = db.get(Job, job_id)
            if job is None:
                return "failed"
            if job.cancel_requested:
                return "canceled"

            job.stage_current = "evalgen"
            cfg_dict = job.config or {}
            clustering_raw = cfg_dict.get("clustering")
            clustering_cfg = (
                ClusteringConfig.model_validate(clustering_raw)
                if isinstance(clustering_raw, dict)
                else get_clustering_config(db)
            )
            gateway = self.gateway_factory(db, job)
            budget_guard = BudgetGuard(job.budget_cap, job.cost_spent)

            stage = db.scalar(
                select(JobStage).where(
                    JobStage.job_id == job_id, JobStage.stage_key == "evalgen"
                )
            )
            assert stage is not None
            stage.status = "running"
            stage.attempts += 1
            stage.started_at = stage.started_at or datetime.now(UTC)
            db.add_all([job, stage])
            db.commit()

            await progress_tracker.emit_stage(
                job_id,
                stage="evalgen",
                status="running",
                done=0,
                total=0,
                failed=0,
                eta_sec=None,
            )

            gen_res, stage_cost = await run_evalcases_generation_for_job(
                db,
                job_id=job_id,
                llm=gateway,
                clustering_cfg=clustering_cfg,
                max_cases=50,
            )
            b_check = budget_guard.add_cost(stage_cost)

        await progress_tracker.emit_cost(
            job_id, spent=budget_guard.spent, cap=budget_guard.budget_cap
        )
        await progress_tracker.emit_stage(
            job_id,
            stage="evalgen",
            status="succeeded",
            done=gen_res.total_primary,
            total=gen_res.total_primary,
            failed=0,
            eta_sec=0,
        )
        await progress_tracker.emit_log(
            job_id,
            level="info",
            message=(
                f"回归评测用例生成完成：保留 {gen_res.total_primary} 条主用例"
                f"（簇内去重折叠 {gen_res.dedup_folded_count} 条）"
            ),
        )
        if b_check.exceeded:
            return "paused_budget"
        return "succeeded"


register_evalgen_executor(execute_evalcases_generation)


def get_pipeline_stage_keys() -> tuple[str, ...]:
    return STAGE_KEYS
