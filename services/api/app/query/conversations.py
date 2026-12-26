"""L3 单条会话原文、evidence 字符偏移定位与同簇上下文导航只读查询。"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.analysis import ClusterMember
from app.models.dataset import Conversation, Message, RedactionStat
from app.models.job import Label
from app.privacy.settings_service import get_redaction_rules
from app.query.clusters import (
    compute_effective_state,
    effective_tree_fast_stats,
    has_membership_overrides,
)
from app.schemas.insights import (
    ConversationClusterRef,
    ConversationDetailResponse,
    ConversationLabelRead,
    ConversationMessageRead,
    ConversationSearchItem,
    ConversationSearchResponse,
    OverviewRedactionRule,
)


def get_conversation_detail(
    db: Session,
    conversation_id: str,
    *,
    job_id: str | None = None,
    cluster_id: str | None = None,
) -> ConversationDetailResponse:
    """获取脱敏后消息序列、打标与证据区间、当前有效所属簇，以及同簇上下条 ID。"""
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise AppError(
            code="E_CONVERSATION_NOT_FOUND",
            message=f"未找到会话：{conversation_id}",
            status_code=404,
            details={"conversation_id": conversation_id},
        )

    messages = list(
        db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.turn.asc(), Message.created_at.asc())
        ).all()
    )

    label_row: Label | None = None
    target_job_id = job_id
    if target_job_id:
        label_row = db.scalar(
            select(Label).where(
                Label.job_id == target_job_id,
                Label.conversation_id == conversation_id,
            )
        )
    else:
        label_row = db.scalar(
            select(Label)
            .where(Label.conversation_id == conversation_id)
            .order_by(Label.created_at.desc())
        )
        if label_row is not None:
            target_job_id = label_row.job_id

    cluster_ref: ConversationClusterRef | None = None
    prev_cid: str | None = None
    next_cid: str | None = None

    if target_job_id:
        if not has_membership_overrides(db, target_job_id):
            # 快路径：仅按复合索引反查单条会话所属簇 + 单簇上下条导航，免加载全量 1 万条标签
            fast_tree = effective_tree_fast_stats(db, target_job_id)
            fast_nodes = {}
            for g in fast_tree.level2:
                fast_nodes[g.id] = g
                for ch in g.children:
                    fast_nodes[ch.id] = ch
            for ch in fast_tree.other_bucket.children:
                fast_nodes[ch.id] = ch

            member_cids = list(
                db.scalars(
                    select(ClusterMember.cluster_id).where(
                        ClusterMember.job_id == target_job_id,
                        ClusterMember.conversation_id == conversation_id,
                    )
                ).all()
            )
            owned_l1 = member_cids[0] if member_cids else None
            nav_l1_ids: list[str] = []
            resolved_id: str | None = None

            if cluster_id == "__other__":
                other_ids = [ch.id for ch in fast_tree.other_bucket.children]
                if owned_l1 in other_ids:
                    nav_l1_ids = other_ids
            elif cluster_id and cluster_id in fast_nodes:
                target_node = fast_nodes[cluster_id]
                if target_node.level == 2:
                    child_ids = [ch.id for ch in target_node.children] + [
                        ch.id
                        for ch in fast_tree.other_bucket.children
                        if ch.parent_id == cluster_id
                    ]
                    if owned_l1 in child_ids:
                        resolved_id = cluster_id
                        nav_l1_ids = child_ids
                elif owned_l1 == cluster_id:
                    resolved_id = cluster_id
                    nav_l1_ids = [cluster_id]

            if resolved_id is None and owned_l1 in fast_nodes:
                resolved_id = owned_l1
                if not nav_l1_ids:
                    nav_l1_ids = [owned_l1]

            if resolved_id and resolved_id in fast_nodes:
                node = fast_nodes[resolved_id]
                parent_label = (
                    fast_nodes[node.parent_id].label
                    if node.parent_id and node.parent_id in fast_nodes
                    else None
                )
                cluster_ref = ConversationClusterRef(
                    cluster_id=node.id,
                    label=node.label,
                    parent_id=node.parent_id,
                    parent_label=parent_label,
                    size=node.size,
                    share=node.share,
                    failure_rate=node.failure_rate,
                )

            if nav_l1_ids:
                siblings = list(
                    db.scalars(
                        select(ClusterMember.conversation_id).where(
                            ClusterMember.job_id == target_job_id,
                            ClusterMember.cluster_id.in_(nav_l1_ids),
                        )
                    ).all()
                )
                if conversation_id in siblings:
                    pos = siblings.index(conversation_id)
                    prev_cid = siblings[pos - 1] if pos > 0 else None
                    next_cid = siblings[pos + 1] if pos + 1 < len(siblings) else None
        else:
            state = compute_effective_state(db, target_job_id, include_excluded=True)
            resolved_cluster_id: str | None = None

            if cluster_id and cluster_id == "__other__":
                other_cids: list[str] = []
                seen: set[str] = set()
                for ch in state.response.other_bucket.children:
                    for cid in state.members_by_cluster.get(ch.id, []):
                        if cid not in seen:
                            seen.add(cid)
                            other_cids.append(cid)
                if conversation_id in seen:
                    idx = other_cids.index(conversation_id)
                    prev_cid = other_cids[idx - 1] if idx > 0 else None
                    next_cid = other_cids[idx + 1] if idx + 1 < len(other_cids) else None

            if cluster_id and cluster_id in state.members_by_cluster:
                if conversation_id in state.members_by_cluster[cluster_id]:
                    resolved_cluster_id = cluster_id

            if resolved_cluster_id is None:
                for l1_id in state.valid_l1_ids:
                    members = state.members_by_cluster.get(l1_id, [])
                    if conversation_id in members:
                        resolved_cluster_id = l1_id
                        break

            if resolved_cluster_id and resolved_cluster_id in state.all_nodes_by_id:
                node = state.all_nodes_by_id[resolved_cluster_id]
                parent_label = None
                if node.parent_id and node.parent_id in state.all_nodes_by_id:
                    parent_label = state.all_nodes_by_id[node.parent_id].label
                cluster_ref = ConversationClusterRef(
                    cluster_id=node.id,
                    label=node.label,
                    parent_id=node.parent_id,
                    parent_label=parent_label,
                    size=node.size,
                    share=node.share,
                    failure_rate=node.failure_rate,
                )
                if prev_cid is None and next_cid is None:
                    siblings = state.members_by_cluster.get(resolved_cluster_id, [])
                    if conversation_id in siblings:
                        pos = siblings.index(conversation_id)
                        prev_cid = siblings[pos - 1] if pos > 0 else None
                        next_cid = siblings[pos + 1] if pos + 1 < len(siblings) else None

    rules_cfg = {r.id: r for r in get_redaction_rules(db)}
    r_stats = list(
        db.scalars(
            select(RedactionStat).where(RedactionStat.dataset_id == conv.dataset_id)
        ).all()
    )
    redactions = [
        OverviewRedactionRule(
            rule_id=rs.rule_id,
            name=rules_cfg[rs.rule_id].name if rs.rule_id in rules_cfg else rs.rule_id,
            placeholder=(
                rules_cfg[rs.rule_id].placeholder
                if rs.rule_id in rules_cfg
                else f"[{rs.rule_id}]"
            ),
            hit_count=int(rs.hit_count),
        )
        for rs in r_stats
        if int(rs.hit_count) > 0
    ]

    label_read = (
        ConversationLabelRead(
            task_summary=label_row.task_summary,
            domain=label_row.domain,
            outcome=label_row.outcome,
            failure_types=list(label_row.failure_types or []),
            signals=list(label_row.signals or []),
            evidence=label_row.evidence,
            evidence_message_id=label_row.evidence_message_id,
            evidence_start=label_row.evidence_start,
            evidence_end=label_row.evidence_end,
            evidence_valid=bool(label_row.evidence_valid),
            confidence=float(label_row.confidence),
            prompt_version=label_row.prompt_version,
        )
        if label_row is not None
        else None
    )

    return ConversationDetailResponse(
        conversation_id=conv.id,
        dataset_id=conv.dataset_id,
        source_id=conv.source_id,
        job_id=target_job_id,
        started_at=conv.started_at,
        turn_count=conv.turn_count,
        truncated=conv.truncated,
        messages=[
            ConversationMessageRead(
                id=m.id,
                role=m.role,
                content=m.content,
                turn=m.turn,
                created_at=m.created_at,
            )
            for m in messages
        ],
        label=label_read,
        cluster=cluster_ref,
        redactions=redactions,
        prev_conversation_id=prev_cid,
        next_conversation_id=next_cid,
    )


def _escape_like(raw: str) -> str:
    return raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_conversations(
    db: Session,
    q: str,
    *,
    job_id: str | None = None,
    limit: int = 5,
) -> ConversationSearchResponse:
    """按会话 ID / source_id / 打标摘要检索脱敏会话，支撑 ⌘K 全局命令面板。"""
    cleaned = (q or "").strip()[:80]
    safe_limit = max(1, min(10, int(limit)))
    if not cleaned:
        return ConversationSearchResponse(items=[])

    pattern = f"%{_escape_like(cleaned)}%"
    items: list[ConversationSearchItem] = []
    seen: set[str] = set()

    # 1. 优先匹配打标摘要或来源 ID（若指定 job_id 则限定任务范围）
    lbl_stmt = (
        select(
            Label.conversation_id,
            Conversation.source_id,
            Label.job_id,
            Label.task_summary,
            Label.outcome,
        )
        .join(Conversation, Conversation.id == Label.conversation_id)
        .where(
            or_(
                Conversation.id.ilike(pattern, escape="\\"),
                Conversation.source_id.ilike(pattern, escape="\\"),
                Label.task_summary.ilike(pattern, escape="\\"),
            )
        )
    )
    if job_id:
        lbl_stmt = lbl_stmt.where(Label.job_id == job_id)
    lbl_stmt = lbl_stmt.order_by(Label.created_at.desc()).limit(safe_limit)

    for conv_id, src_id, lbl_job_id, summary, outcome in db.execute(lbl_stmt).all():
        if conv_id in seen:
            continue
        seen.add(conv_id)
        items.append(
            ConversationSearchItem(
                conversation_id=conv_id,
                source_id=src_id,
                job_id=lbl_job_id,
                task_summary=summary or "",
                outcome=outcome,
            )
        )

    # 2. 若未满上限，补充匹配尚无打标记录的会话 ID / source_id
    if len(items) < safe_limit:
        rem = safe_limit - len(items)
        conv_stmt = (
            select(Conversation.id, Conversation.source_id)
            .where(
                or_(
                    Conversation.id.ilike(pattern, escape="\\"),
                    Conversation.source_id.ilike(pattern, escape="\\"),
                )
            )
            .order_by(Conversation.created_at.desc())
            .limit(rem + len(seen))
        )
        extra_convs = [
            (cid, sid)
            for cid, sid in db.execute(conv_stmt).all()
            if cid not in seen
        ][:rem]
        if extra_convs:
            extra_ids = [cid for cid, _ in extra_convs]
            first_msgs: dict[str, str] = {}
            for m in db.scalars(
                select(Message)
                .where(Message.conversation_id.in_(extra_ids))
                .order_by(Message.conversation_id.asc(), Message.turn.asc())
            ).all():
                if m.conversation_id not in first_msgs and m.content:
                    first_msgs[m.conversation_id] = m.content[:48]
            for cid, sid in extra_convs:
                items.append(
                    ConversationSearchItem(
                        conversation_id=cid,
                        source_id=sid,
                        job_id=job_id,
                        task_summary=first_msgs.get(cid, ""),
                        outcome=None,
                    )
                )

    return ConversationSearchResponse(items=items)
