"""L3 只读机会排序与 Markdown 导出查询层（复用 app/core/metrics.py 口径）。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.metrics import compute_opportunity_score
from app.export.opportunity_md import (
    render_opportunities_batch_markdown,
    render_opportunity_markdown,
)
from app.models.analysis import Opportunity
from app.models.dataset import Conversation
from app.models.job import Job, Label
from app.privacy.settings_service import get_scoring_settings
from app.query.clusters import effective_tree_fast_stats
from app.schemas.opportunities import (
    OpportunityComponents,
    OpportunityEvidenceRef,
    OpportunityListResponse,
    OpportunityRead,
    OpportunityWeightsPayload,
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


def _build_evidence_map(
    db: Session,
    job_id: str,
    rows: list[Opportunity],
) -> dict[str, OpportunityEvidenceRef]:
    all_cids: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for cid in (row.evidence_conversation_ids or [])[:3]:
            if cid not in seen:
                seen.add(cid)
                all_cids.append(cid)

    if not all_cids:
        return {}

    conv_source: dict[str, str] = {}
    label_by_cid: dict[str, Label] = {}
    for start in range(0, len(all_cids), 800):
        chunk = all_cids[start : start + 800]
        for conv in db.scalars(select(Conversation).where(Conversation.id.in_(chunk))).all():
            conv_source[conv.id] = conv.source_id
        for lb in db.scalars(
            select(Label).where(Label.job_id == job_id, Label.conversation_id.in_(chunk))
        ).all():
            label_by_cid[lb.conversation_id] = lb

    out: dict[str, OpportunityEvidenceRef] = {}
    for cid in all_cids:
        lb = label_by_cid.get(cid)
        if lb is None:
            continue
        out[cid] = OpportunityEvidenceRef(
            conversation_id=cid,
            source_id=conv_source.get(cid, cid),
            task_summary=lb.task_summary,
            outcome=lb.outcome,
            evidence=lb.evidence,
        )
    return out


def _resolve_merged_target(
    cluster_id: str,
    merge_map: dict[str, str],
) -> str | None:
    """沿 merge 叠加记录追踪最终有效目标簇（带防环保护）。"""
    cur = cluster_id
    visited: set[str] = set()
    while cur in merge_map and cur not in visited:
        visited.add(cur)
        nxt = merge_map[cur]
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur if cur != cluster_id else None


def _to_opportunity_read(
    row: Opportunity,
    *,
    cluster_id: str | None = None,
    cluster_label: str,
    parent_label: str | None,
    size: int,
    components: OpportunityComponents,
    score: float,
    rank: int,
    evidence_map: dict[str, OpportunityEvidenceRef],
    card_md_override: str | None = None,
    cluster_adjusted: bool = False,
    cluster_adjust_note: str | None = None,
) -> OpportunityRead:
    evidences = [
        evidence_map[cid]
        for cid in (row.evidence_conversation_ids or [])[:3]
        if cid in evidence_map
    ]
    return OpportunityRead(
        id=row.id,
        job_id=row.job_id,
        cluster_id=cluster_id or row.cluster_id,
        cluster_label=cluster_label,
        parent_label=parent_label,
        size=size,
        title=row.title,
        problem=row.problem,
        suggestions=list(row.suggestion or []),
        evidence_conversations=evidences,
        components=components,
        score=score,
        rank=rank,
        status=row.status,  # type: ignore[arg-type]
        ignore_reason=row.ignore_reason,
        card_md=card_md_override if card_md_override is not None else row.card_md,
        cluster_adjusted=cluster_adjusted,
        cluster_adjust_note=cluster_adjust_note,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


def list_job_opportunities(
    db: Session,
    job_id: str,
    *,
    w1: float | None = None,
    w2: float | None = None,
    w3: float | None = None,
    w4: float | None = None,
    status: str | None = None,
) -> OpportunityListResponse:
    """获取当前任务的机会候选清单（返回四维分项、重排得分与北极星采纳指标）。"""
    _require_job(db, job_id)
    scoring_cfg = get_scoring_settings(db)
    active_prof = next(
        (p for p in scoring_cfg.profiles if p.name == scoring_cfg.active_profile),
        scoring_cfg.profiles[0] if scoring_cfg.profiles else None,
    )
    eff_w1 = w1 if w1 is not None else (active_prof.w1 if active_prof else 1.0)
    eff_w2 = w2 if w2 is not None else (active_prof.w2 if active_prof else 1.0)
    eff_w3 = w3 if w3 is not None else (active_prof.w3 if active_prof else 1.0)
    eff_w4 = w4 if w4 is not None else (active_prof.w4 if active_prof else 1.0)

    is_default_weights = all(
        abs(a - b) < 1e-6 for a, b in ((eff_w1, 1.0), (eff_w2, 1.0), (eff_w3, 1.0), (eff_w4, 1.0))
    )

    tree = effective_tree_fast_stats(db, job_id)
    unclassified_failed_count = sum(
        max(0, round((1.0 - ch.success_rate - ch.unknown_rate) * ch.size))
        for ch in tree.other_bucket.children
    )
    unclassified_cluster_count = sum(
        1
        for ch in tree.other_bucket.children
        if max(0, round((1.0 - ch.success_rate - ch.unknown_rate) * ch.size)) > 0
    )

    rows = list(
        db.scalars(
            select(Opportunity)
            .where(Opportunity.job_id == job_id)
            .order_by(Opportunity.rank.asc(), Opportunity.score.desc())
        ).all()
    )
    if not rows:
        return OpportunityListResponse(
            job_id=job_id,
            weights=OpportunityWeightsPayload(w1=eff_w1, w2=eff_w2, w3=eff_w3, w4=eff_w4),
            active_profile=scoring_cfg.active_profile if active_prof else "均衡",
            unclassified_failed_count=unclassified_failed_count,
            unclassified_cluster_count=unclassified_cluster_count,
        )

    l2_labels = {g.id: g.label for g in tree.level2}
    l1_meta = {}
    for g in tree.level2:
        for ch in g.children:
            l1_meta[ch.id] = (ch.label, g.label, ch)
    for ch in tree.other_bucket.children:
        l1_meta[ch.id] = (ch.label, l2_labels.get(ch.parent_id or ""), ch)

    excluded_set = set(tree.excluded_cluster_ids)
    merge_map: dict[str, str] = {}
    for ov in tree.overrides:
        if ov.kind == "merge" and ov.source_cluster_id and ov.target_cluster_id:
            merge_map[ov.source_cluster_id] = ov.target_cluster_id

    direct_active_cids = {
        r.cluster_id
        for r in rows
        if r.cluster_id in l1_meta and r.cluster_id not in excluded_set
    }

    ev_map = _build_evidence_map(db, job_id, rows)

    effective_rows: list[tuple[Opportunity, str, bool, str | None]] = []
    excluded_filtered_count = 0
    for r in rows:
        if r.cluster_id in excluded_set:
            excluded_filtered_count += 1
            continue
        if r.cluster_id in l1_meta:
            effective_rows.append((r, r.cluster_id, False, None))
            continue

        merged_dst = _resolve_merged_target(r.cluster_id, merge_map)
        if not merged_dst or merged_dst in excluded_set or merged_dst not in l1_meta:
            excluded_filtered_count += 1
            continue
        if merged_dst in direct_active_cids:
            excluded_filtered_count += 1
            continue
        direct_active_cids.add(merged_dst)
        effective_rows.append(
            (r, merged_dst, True, "原簇已合并，统计已按合并后有效簇同步")
        )

    adopted_cnt = sum(1 for r, _, _, _ in effective_rows if r.status == "adopted")
    ignored_cnt = sum(1 for r, _, _, _ in effective_rows if r.status == "ignored")
    pending_cnt = sum(1 for r, _, _, _ in effective_rows if r.status == "pending")
    decided_total = len(effective_rows)
    adoption_rate = round(adopted_cnt / decided_total, 4) if decided_total > 0 else 0.0

    computed_items: list[OpportunityRead] = []
    for r, eff_cid, is_adjusted, adjust_note in effective_rows:
        raw_comp = r.components or {}
        if eff_cid in l1_meta:
            c_label, p_label, node = l1_meta[eff_cid]
            vw = float(
                scoring_cfg.category_value_weights.get(
                    p_label or "", raw_comp.get("value_weight", node.value_weight)
                )
            )
            comp = OpportunityComponents(
                share=node.share,
                failure_rate=node.failure_rate,
                value_weight=vw,
                dsat_coeff=node.dsat_coeff,
            )
            size = node.size
        else:
            c_label = eff_cid
            p_label = None
            comp = OpportunityComponents(
                share=float(raw_comp.get("share", 0.0)),
                failure_rate=float(raw_comp.get("failure_rate", 0.0)),
                value_weight=float(raw_comp.get("value_weight", 3.0)),
                dsat_coeff=float(raw_comp.get("dsat_coeff", 1.0)),
            )
            size = int(raw_comp.get("size", 0))

        dyn_score = compute_opportunity_score(
            share=comp.share,
            failure_rate=comp.failure_rate,
            value_weight=comp.value_weight,
            dsat_coeff=comp.dsat_coeff,
            w1=eff_w1,
            w2=eff_w2,
            w3=eff_w3,
            w4=eff_w4,
        )
        computed_items.append(
            _to_opportunity_read(
                r,
                cluster_id=eff_cid,
                cluster_label=c_label,
                parent_label=p_label,
                size=size,
                components=comp,
                score=dyn_score,
                rank=r.rank,
                evidence_map=ev_map,
                cluster_adjusted=is_adjusted,
                cluster_adjust_note=adjust_note,
            )
        )

    if not is_default_weights:
        computed_items.sort(
            key=lambda it: (1 if it.status == "ignored" else 0, -it.score, it.id)
        )
        computed_items = [
            it.model_copy(update={"rank": idx})
            for idx, it in enumerate(computed_items, start=1)
        ]

    if status:
        computed_items = [it for it in computed_items if it.status == status]

    return OpportunityListResponse(
        job_id=job_id,
        weights=OpportunityWeightsPayload(w1=eff_w1, w2=eff_w2, w3=eff_w3, w4=eff_w4),
        active_profile=scoring_cfg.active_profile if is_default_weights else "自定义参数",
        items=computed_items,
        total=len(computed_items),
        adopted_count=adopted_cnt,
        ignored_count=ignored_cnt,
        pending_count=pending_cnt,
        north_star_adoption_rate=adoption_rate,
        unclassified_failed_count=unclassified_failed_count,
        unclassified_cluster_count=unclassified_cluster_count,
        excluded_filtered_count=excluded_filtered_count,
    )


def get_opportunity_detail(db: Session, opportunity_id: str) -> OpportunityRead:
    """获取单张机会卡片详情。"""
    row = db.get(Opportunity, opportunity_id)
    if row is None:
        raise AppError(
            code="E_OPPORTUNITY_NOT_FOUND",
            message=f"未找到机会卡片：{opportunity_id}",
            status_code=404,
            details={"opportunity_id": opportunity_id},
        )
    res = list_job_opportunities(db, row.job_id)
    for item in res.items:
        if item.id == opportunity_id:
            return item
    raise AppError(
        code="E_OPPORTUNITY_NOT_FOUND",
        message=f"未找到机会卡片：{opportunity_id}",
        status_code=404,
    )


def export_opportunity_md(db: Session, opportunity_id: str) -> tuple[str, str]:
    """导出单张机会卡片 Markdown，返回 (filename, markdown_content)。"""
    item = get_opportunity_detail(db, opportunity_id)
    md = render_opportunity_markdown(
        rank=item.rank,
        title=item.title,
        cluster_id=item.cluster_id,
        cluster_label=item.cluster_label,
        job_id=item.job_id,
        size=item.size,
        share=item.components.share,
        failure_rate=item.components.failure_rate,
        value_weight=item.components.value_weight,
        dsat_coeff=item.components.dsat_coeff,
        score=item.score,
        problem=item.problem,
        suggestions=item.suggestions,
        evidences=item.evidence_conversations,
        status=item.status,
        ignore_reason=item.ignore_reason,
    )
    return f"opportunity_{item.rank}_{item.id}.md", md


def export_job_opportunities_md(
    db: Session,
    job_id: str,
    *,
    w1: float | None = None,
    w2: float | None = None,
    w3: float | None = None,
    w4: float | None = None,
) -> tuple[str, str]:
    """批量导出当前任务下改进机会清单 Markdown。"""
    job = _require_job(db, job_id)
    listing = list_job_opportunities(db, job_id, w1=w1, w2=w2, w3=w3, w4=w4)
    md = render_opportunities_batch_markdown(
        job_id=job_id,
        job_name=job.name,
        formula=listing.formula,
        active_profile=listing.active_profile,
        adopted_count=listing.adopted_count,
        total_count=listing.total,
        items=listing.items,
    )
    return f"opportunities_{job_id}.md", md
