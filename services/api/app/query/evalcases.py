"""L3 只读评测集查询与导出组装层（严禁 import analysis / llm / ingest）。"""

from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.export.evalcases_jsonl import render_evalcases_jsonl, render_promptfoo_yaml
from app.models.analysis import Cluster
from app.models.dataset import Conversation, Dataset
from app.models.eval import EvalCase
from app.models.job import Job
from app.schemas.evalcases import (
    EvalCaseContextItem,
    EvalCaseDuplicateRef,
    EvalCaseListResponse,
    EvalCaseRead,
    EvalCaseStats,
    EvalRubricPayload,
    EvalSetListResponse,
    EvalSetSummary,
)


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


def compute_eval_case_stats(rows: Sequence[EvalCase]) -> EvalCaseStats:
    """统计主用例队列计数、人工确认通过率与平均单条审核耗时。"""
    primary_rows = [r for r in rows if r.dedup_group is None]
    folded_count = sum(1 for r in rows if r.dedup_group is not None)
    draft_count = sum(1 for r in primary_rows if r.status == "draft")
    confirmed_count = sum(1 for r in primary_rows if r.status == "confirmed")
    rejected_count = sum(1 for r in primary_rows if r.status == "rejected")
    reviewed_count = confirmed_count + rejected_count
    approval_rate = (
        round(confirmed_count / reviewed_count, 4) if reviewed_count > 0 else 0.0
    )
    review_times = [int(r.review_ms) for r in primary_rows if r.review_ms is not None]
    avg_review_ms = (
        int(round(sum(review_times) / len(review_times))) if review_times else None
    )
    return EvalCaseStats(
        total_primary=len(primary_rows),
        draft_count=draft_count,
        confirmed_count=confirmed_count,
        rejected_count=rejected_count,
        dedup_folded_count=folded_count,
        reviewed_count=reviewed_count,
        approval_rate=approval_rate,
        avg_review_ms=avg_review_ms,
    )


def _to_eval_case_read(
    row: EvalCase,
    *,
    src_by_cid: dict[str, str],
    cluster_labels: dict[str, str],
    dups_by_primary: dict[str, list[EvalCase]],
) -> EvalCaseRead:
    raw_ctx = row.context if isinstance(row.context, list) else []
    ctx_items: list[EvalCaseContextItem] = []
    for c in raw_ctx:
        if isinstance(c, dict) and str(c.get("role") or "user") == "user":
            txt = str(c.get("content") or "").strip()
            if txt:
                ctx_items.append(
                    EvalCaseContextItem(
                        role="user",
                        content=txt,
                        turn=int(c.get("turn") or 1),
                    )
                )

    raw_rubric = row.rubric if isinstance(row.rubric, dict) else {}
    must = [str(s) for s in (raw_rubric.get("must") or []) if str(s).strip()]
    must_not = [str(s) for s in (raw_rubric.get("must_not") or []) if str(s).strip()]
    if not must:
        must = ["准确回应用户诉求并给出清晰结论"]

    dup_rows = dups_by_primary.get(row.id, [])
    dup_refs = [
        EvalCaseDuplicateRef(
            id=d.id,
            source_conversation_id=d.source_conversation_id,
            source_id=src_by_cid.get(d.source_conversation_id, d.source_conversation_id),
            input=d.input,
        )
        for d in dup_rows
    ]

    status_val = row.status if row.status in ("draft", "confirmed", "rejected") else "draft"
    return EvalCaseRead(
        id=row.id,
        job_id=row.job_id,
        source_conversation_id=row.source_conversation_id,
        source_id=src_by_cid.get(row.source_conversation_id, row.source_conversation_id),
        cluster_id=row.cluster_id,
        cluster_label=cluster_labels.get(row.cluster_id or "", "未归类"),
        failure_type=row.failure_type,
        input=row.input,
        context=ctx_items,
        rubric=EvalRubricPayload(must=must, must_not=must_not),
        status=status_val,  # type: ignore[arg-type]
        edited=bool(row.edited),
        reject_reason=row.reject_reason,
        review_ms=row.review_ms,
        dedup_group=row.dedup_group,
        duplicate_count=len(dup_refs),
        duplicates=dup_refs,
        created_at=row.created_at,
    )


def build_single_eval_case_read(db: Session, row: EvalCase) -> EvalCaseRead:
    """构建单条 EvalCaseRead（含所属簇名称、source_id 与关联去重折叠列表）。"""
    conv = db.get(Conversation, row.source_conversation_id)
    src_map = {row.source_conversation_id: conv.source_id} if conv else {}
    cluster_labels: dict[str, str] = {}
    if row.cluster_id:
        cluster = db.get(Cluster, row.cluster_id)
        if cluster is not None:
            cluster_labels[row.cluster_id] = cluster.label

    dups = list(
        db.scalars(
            select(EvalCase)
            .where(EvalCase.job_id == row.job_id, EvalCase.dedup_group == row.id)
            .order_by(EvalCase.created_at.asc(), EvalCase.id.asc())
        ).all()
    )
    if dups:
        dup_cids = list({d.source_conversation_id for d in dups})
        for cv in db.scalars(select(Conversation).where(Conversation.id.in_(dup_cids))).all():
            src_map[cv.id] = cv.source_id

    return _to_eval_case_read(
        row,
        src_by_cid=src_map,
        cluster_labels=cluster_labels,
        dups_by_primary={row.id: dups},
    )


def list_job_evalcases(
    db: Session,
    job_id: str,
    *,
    status: str | None = None,
    cluster_id: str | None = None,
    include_duplicates: bool = False,
) -> EvalCaseListResponse:
    """获取任务下评测用例列表与审核进度统计。"""
    _require_job(db, job_id)
    all_rows = list(
        db.scalars(
            select(EvalCase)
            .where(EvalCase.job_id == job_id)
            .order_by(EvalCase.created_at.asc(), EvalCase.id.asc())
        ).all()
    )
    stats = compute_eval_case_stats(all_rows)
    if not all_rows:
        return EvalCaseListResponse(job_id=job_id, items=[], stats=stats)

    cids = list({r.source_conversation_id for r in all_rows})
    src_by_cid: dict[str, str] = {}
    for start in range(0, len(cids), 800):
        for cv in db.scalars(
            select(Conversation).where(Conversation.id.in_(cids[start : start + 800]))
        ).all():
            src_by_cid[cv.id] = cv.source_id

    cluster_ids = list({r.cluster_id for r in all_rows if r.cluster_id})
    cluster_labels: dict[str, str] = {}
    if cluster_ids:
        for cl in db.scalars(select(Cluster).where(Cluster.id.in_(cluster_ids))).all():
            cluster_labels[cl.id] = cl.label

    dups_by_primary: dict[str, list[EvalCase]] = defaultdict(list)
    for r in all_rows:
        if r.dedup_group:
            dups_by_primary[r.dedup_group].append(r)

    target_rows = (
        all_rows
        if include_duplicates
        else [r for r in all_rows if r.dedup_group is None]
    )
    if status in ("draft", "confirmed", "rejected"):
        target_rows = [r for r in target_rows if r.status == status]
    if cluster_id:
        target_rows = [r for r in target_rows if r.cluster_id == cluster_id]

    items = [
        _to_eval_case_read(
            r,
            src_by_cid=src_by_cid,
            cluster_labels=cluster_labels,
            dups_by_primary=dups_by_primary,
        )
        for r in target_rows
    ]
    return EvalCaseListResponse(job_id=job_id, items=items, stats=stats)


def list_eval_sets(db: Session) -> EvalSetListResponse:
    """按任务汇总全局评测集资产列表（支撑 /evals 页）。"""
    jobs = list(db.scalars(select(Job).order_by(Job.created_at.desc())).all())
    if not jobs:
        return EvalSetListResponse(items=[])

    ds_ids = list({j.dataset_id for j in jobs})
    ds_names = {
        ds.id: ds.name
        for ds in db.scalars(select(Dataset).where(Dataset.id.in_(ds_ids))).all()
    }

    # 轻量列投影聚合统计，避免拉取全表 input / context / rubric 大字段
    case_rows = db.execute(
        select(
            EvalCase.job_id,
            EvalCase.dedup_group,
            EvalCase.status,
            EvalCase.review_ms,
        )
    ).all()
    grouped_counts: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "draft": 0, "confirmed": 0, "rejected": 0, "folded": 0}
    )
    review_times_by_job: dict[str, list[int]] = defaultdict(list)
    for jid, dedup_group, status, review_ms in case_rows:
        bucket = grouped_counts[jid]
        if dedup_group is not None:
            bucket["folded"] += 1
            continue
        bucket["total"] += 1
        if status == "confirmed":
            bucket["confirmed"] += 1
        elif status == "rejected":
            bucket["rejected"] += 1
        else:
            bucket["draft"] += 1
        if review_ms is not None:
            review_times_by_job[jid].append(int(review_ms))

    summaries: list[EvalSetSummary] = []
    for job in jobs:
        bucket = grouped_counts.get(job.id)
        if bucket is None and job.stage_current != "evalgen":
            continue
        if bucket is None:
            continue
        total_p = bucket["total"]
        folded = bucket["folded"]
        if total_p == 0 and folded == 0:
            continue
        confirmed = bucket["confirmed"]
        rejected = bucket["rejected"]
        reviewed = confirmed + rejected
        approval_rate = round(confirmed / reviewed, 4) if reviewed > 0 else 0.0
        r_times = review_times_by_job.get(job.id)
        avg_review_ms = int(round(sum(r_times) / len(r_times))) if r_times else None
        summaries.append(
            EvalSetSummary(
                job_id=job.id,
                job_name=job.name,
                dataset_name=ds_names.get(job.dataset_id, job.dataset_id),
                status=job.status,
                total_primary=total_p,
                confirmed_count=confirmed,
                draft_count=bucket["draft"],
                rejected_count=rejected,
                dedup_folded_count=folded,
                approval_rate=approval_rate,
                avg_review_ms=avg_review_ms,
                created_at=job.created_at,
            )
        )
    return EvalSetListResponse(items=summaries)


def export_job_evalcases_jsonl(
    db: Session,
    job_id: str,
    *,
    status: str = "confirmed",
) -> tuple[str, str]:
    """导出任务评测用例 JSONL（默认仅导出已确认的主用例，支持 status=all）。"""
    res = list_job_evalcases(db, job_id, include_duplicates=False)
    if status == "all":
        export_items = [c for c in res.items if c.status != "rejected"]
    else:
        export_items = [c for c in res.items if c.status == "confirmed"]
    jsonl_text = render_evalcases_jsonl(export_items)
    filename = f"evalcases_{job_id}_{status}.jsonl"
    return filename, jsonl_text


def export_job_promptfoo_yaml(
    db: Session,
    job_id: str,
    *,
    status: str = "confirmed",
) -> tuple[str, str]:
    """生成对应任务导出的 promptfoo.yaml 配置示例。"""
    job = _require_job(db, job_id)
    jsonl_filename = f"evalcases_{job_id}_{status}.jsonl"
    yaml_text = render_promptfoo_yaml(
        job_id=job_id,
        job_name=job.name,
        jsonl_filename=jsonl_filename,
    )
    return f"evalcases_{job_id}.promptfoo.yaml", yaml_text
