"""机会卡片采纳 / 忽略决策写入服务（忽略必填原因，决策后重算并落库 rank 与 card_md）。"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.export.opportunity_md import render_opportunity_markdown
from app.jobs.guards import ensure_job_writable
from app.models.analysis import Opportunity
from app.models.job import Job
from app.query.opportunities import get_opportunity_detail, list_job_opportunities
from app.schemas.opportunities import OpportunityDecisionRequest, OpportunityDecisionResponse


def decide_opportunity(
    db: Session,
    opportunity_id: str,
    payload: OpportunityDecisionRequest,
    *,
    allow_demo: bool = False,
) -> OpportunityDecisionResponse:
    """采纳、忽略或恢复待定机会卡片，并在忽略时强制校验原因非空。"""
    target = db.get(Opportunity, opportunity_id)
    if target is None:
        raise AppError(
            code="E_OPPORTUNITY_NOT_FOUND",
            message=f"未找到机会卡片：{opportunity_id}",
            status_code=404,
            details={"opportunity_id": opportunity_id},
        )
    ensure_job_writable(db.get(Job, target.job_id), allow_demo=allow_demo)

    clean_reason = (payload.ignore_reason or "").strip() or None
    if payload.status == "ignored" and not clean_reason:
        raise AppError(
            code="E_IGNORE_REASON_REQUIRED",
            message="忽略机会卡片时必须填写原因",
            status_code=400,
            details={"opportunity_id": opportunity_id},
        )

    now = datetime.now(UTC)
    target.status = payload.status
    target.ignore_reason = clean_reason if payload.status == "ignored" else None
    target.decided_at = now if payload.status in ("adopted", "ignored") else None
    db.add(target)
    db.flush()

    # 按默认分数降序、已忽略置后重算同任务下全量 rank 并落库，保证跨会话与导出一致
    siblings = list(
        db.scalars(
            select(Opportunity)
            .where(Opportunity.job_id == target.job_id)
            .order_by(Opportunity.score.desc(), Opportunity.id.asc())
        ).all()
    )
    siblings.sort(key=lambda row: (1 if row.status == "ignored" else 0, -row.score, row.id))
    for new_rank, row in enumerate(siblings, start=1):
        row.rank = new_rank
        db.add(row)
    db.commit()

    # 同步刷新该卡片的最新 Markdown 文本（含采纳/忽略状态与最新 rank）
    refreshed_item = get_opportunity_detail(db, opportunity_id)
    updated_md = render_opportunity_markdown(
        rank=refreshed_item.rank,
        title=refreshed_item.title,
        cluster_id=refreshed_item.cluster_id,
        cluster_label=refreshed_item.cluster_label,
        job_id=refreshed_item.job_id,
        size=refreshed_item.size,
        share=refreshed_item.components.share,
        failure_rate=refreshed_item.components.failure_rate,
        value_weight=refreshed_item.components.value_weight,
        dsat_coeff=refreshed_item.components.dsat_coeff,
        score=refreshed_item.score,
        problem=refreshed_item.problem,
        suggestions=refreshed_item.suggestions,
        evidences=refreshed_item.evidence_conversations,
        status=refreshed_item.status,
        ignore_reason=refreshed_item.ignore_reason,
    )
    target.card_md = updated_md
    db.add(target)
    db.commit()

    listing = list_job_opportunities(db, target.job_id)
    latest_item = next(
        (it for it in listing.items if it.id == opportunity_id),
        refreshed_item.model_copy(update={"card_md": updated_md}),
    )
    return OpportunityDecisionResponse(
        opportunity=latest_item,
        adopted_count=listing.adopted_count,
        ignored_count=listing.ignored_count,
        pending_count=listing.pending_count,
        north_star_adoption_rate=listing.north_star_adoption_rate,
    )
