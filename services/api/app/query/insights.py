"""L3 洞察看板只读聚合查询（/overview、/map、/heatmap），严禁依赖 L2 analysis/llm。"""

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.metrics import compute_dsat_rate, compute_failure_rate
from app.models.dataset import Conversation, Dataset, RedactionStat
from app.models.job import Job, Label, LabelTask
from app.privacy.settings_service import get_redaction_rules
from app.query.clusters import effective_tree_fast_stats
from app.schemas.clusters import ClusterNodeRead, EffectiveClusterTreeResponse
from app.schemas.insights import (
    FAILURE_TYPE_LABELS,
    FAILURE_TYPE_ORDER,
    JobHeatmapResponse,
    JobMapResponse,
    JobOverviewResponse,
    MapClusterCard,
    MapLevel2Group,
    OverviewDataQuality,
    OverviewKpis,
    OverviewRedactionRule,
    OverviewRedactions,
    OverviewSignalItem,
    OverviewTotals,
    SignalClusterRef,
)


def _require_job_and_dataset(db: Session, job_id: str) -> tuple[Job, Dataset | None]:
    job = db.get(Job, job_id)
    if job is None:
        raise AppError(
            code="E_JOB_NOT_FOUND",
            message=f"没有找到分析任务：{job_id}",
            status_code=404,
            details={"job_id": job_id},
        )
    dataset = db.get(Dataset, job.dataset_id)
    return job, dataset


def _build_heatmap_from_tree(
    job_id: str,
    tree: EffectiveClusterTreeResponse,
) -> JobHeatmapResponse:
    """基于有效簇树的 L2 大类与 6 类失败计数构造矩阵（N <= 15）。"""
    cols = tree.level2[:15]
    if not cols:
        return JobHeatmapResponse(
            job_id=job_id,
            y_codes=list(FAILURE_TYPE_ORDER),
            y_labels=[FAILURE_TYPE_LABELS[c] for c in FAILURE_TYPE_ORDER],
            matrix=[[] for _ in FAILURE_TYPE_ORDER],
            y_totals=[0 for _ in FAILURE_TYPE_ORDER],
        )

    global_fail_counts: Counter[str] = Counter()
    for col in cols:
        for code in FAILURE_TYPE_ORDER:
            global_fail_counts[code] += int(col.failure_breakdown.get(code, 0))

    sorted_codes = sorted(
        FAILURE_TYPE_ORDER,
        key=lambda c: (-global_fail_counts[c], FAILURE_TYPE_ORDER.index(c)),
    )

    matrix: list[list[int]] = []
    y_totals: list[int] = []
    for code in sorted_codes:
        row_vals = [int(col.failure_breakdown.get(code, 0)) for col in cols]
        matrix.append(row_vals)
        y_totals.append(sum(row_vals))

    x_totals = [
        sum(matrix[r][c_idx] for r in range(len(sorted_codes)))
        for c_idx in range(len(cols))
    ]

    return JobHeatmapResponse(
        job_id=job_id,
        x=[col.label for col in cols],
        x_cluster_ids=[col.id for col in cols],
        x_sizes=[col.size for col in cols],
        y_codes=sorted_codes,
        y_labels=[FAILURE_TYPE_LABELS[c] for c in sorted_codes],
        matrix=matrix,
        x_totals=x_totals,
        y_totals=y_totals,
        total_failures=sum(x_totals),
    )


def _generate_deterministic_headline(
    all_l1: list[ClusterNodeRead],
    total_conversations: int,
) -> str:
    """严格遵循 04_设计规格_见微.md §4.5 的确定性模板生成一句话导语，不经 LLM。"""
    if not all_l1 or total_conversations <= 0:
        return "当前尚未产出有效意图簇，请确认已完成聚类或调整聚类最小样本数。"

    by_size = sorted(all_l1, key=lambda c: (-c.size, c.id))
    top3 = by_size[:3]
    best = max(top3, key=lambda c: (c.failure_rate, c.size))
    share_pct = round(best.share * 100, 1)
    fail_pct = round(best.failure_rate * 100, 1)

    if best.failure_rate <= 0:
        top1 = by_size[0]
        return (
            f"「{top1.label}」占 {round(top1.share * 100, 1)}%（{top1.size} 条），"
            "头部意图暂未发现失败集中情况。"
        )
    return f"「{best.label}」占 {share_pct}%，失败率 {fail_pct}%，是本期最大改进空间。"


def _fetch_sample_summaries(
    db: Session,
    job_id: str,
    nodes: list[ClusterNodeRead],
) -> dict[str, str]:
    """批量拉取代表样本的一句话摘要（零 N+1 查询）。"""
    sample_ids: list[str] = []
    seen: set[str] = set()
    for n in nodes:
        for cid in n.sample_conversation_ids[:3]:
            if cid not in seen:
                seen.add(cid)
                sample_ids.append(cid)

    summaries: dict[str, str] = {}
    for start in range(0, len(sample_ids), 800):
        chunk = sample_ids[start : start + 800]
        rows = db.execute(
            select(Label.conversation_id, Label.task_summary).where(
                Label.job_id == job_id,
                Label.conversation_id.in_(chunk),
            )
        ).all()
        for cid, summary in rows:
            summaries[cid] = summary
    return summaries


def _to_map_card(
    node: ClusterNodeRead,
    summaries: dict[str, str],
) -> MapClusterCard:
    sample_texts = [
        summaries[cid]
        for cid in node.sample_conversation_ids[:3]
        if cid in summaries and summaries[cid]
    ]
    return MapClusterCard(
        id=node.id,
        parent_id=node.parent_id,
        label=node.label,
        description=node.description,
        size=node.size,
        effective_size=node.effective_size,
        share=node.share,
        failure_rate=node.failure_rate,
        dsat_rate=node.dsat_rate,
        signal_breakdown=node.signal_breakdown,
        failure_breakdown=node.failure_breakdown,
        sample_summaries=sample_texts,
        is_other=node.is_other,
        is_outlier=node.is_outlier,
    )


def _build_map_from_tree(
    db: Session,
    job_id: str,
    tree: EffectiveClusterTreeResponse,
    *,
    signal: str | None = None,
) -> JobMapResponse:
    visible_l1 = [ch for l2 in tree.level2 for ch in l2.children]
    all_l1 = visible_l1 + list(tree.other_bucket.children)
    summaries = _fetch_sample_summaries(db, job_id, all_l1)

    headline = _generate_deterministic_headline(all_l1, tree.total_conversations)

    l2_groups: list[MapLevel2Group] = []
    for l2 in tree.level2:
        cards = [
            _to_map_card(ch, summaries)
            for ch in l2.children
            if not signal or int(ch.signal_breakdown.get(signal, 0)) > 0
        ]
        if signal and not cards:
            continue
        l2_groups.append(
            MapLevel2Group(
                id=l2.id,
                label=l2.label,
                description=l2.description,
                size=l2.size,
                effective_size=l2.effective_size,
                share=l2.share,
                failure_rate=l2.failure_rate,
                dsat_rate=l2.dsat_rate,
                children=cards,
            )
        )

    other_cards = [
        _to_map_card(ch, summaries)
        for ch in tree.other_bucket.children
        if not signal or int(ch.signal_breakdown.get(signal, 0)) > 0
    ]

    return JobMapResponse(
        job_id=job_id,
        headline=headline,
        total_conversations=tree.total_conversations,
        total_effective_conversations=tree.total_effective_conversations,
        active_signal=signal,
        level2=l2_groups,
        other_clusters=other_cards,
        other_size=tree.other_bucket.size,
        other_share=tree.other_bucket.share,
        other_failure_rate=tree.other_bucket.failure_rate,
    )


def get_job_heatmap(db: Session, job_id: str) -> JobHeatmapResponse:
    """获取任务级 6 类失败 × 意图大类分布矩阵。"""
    _require_job_and_dataset(db, job_id)
    tree = effective_tree_fast_stats(db, job_id)
    return _build_heatmap_from_tree(job_id, tree)


def get_job_map(
    db: Session,
    job_id: str,
    *,
    signal: str | None = None,
) -> JobMapResponse:
    """获取 /map 页面所需两层簇卡树与确定性导语。"""
    _require_job_and_dataset(db, job_id)
    tree = effective_tree_fast_stats(db, job_id)
    return _build_map_from_tree(db, job_id, tree, signal=signal)


def get_job_overview(db: Session, job_id: str) -> JobOverviewResponse:
    """获取看板 /overview 首屏所需全部预聚合指标（单次请求完成首屏）。"""
    job, dataset = _require_job_and_dataset(db, job_id)
    tree = effective_tree_fast_stats(db, job_id)

    # 轻量 SQL 聚合 outcomes 与 evidence 有效性（不拉取 1 万行文本对象）
    agg_rows = db.execute(
        select(Label.outcome, Label.evidence_valid, func.count())
        .where(Label.job_id == job_id)
        .group_by(Label.outcome, Label.evidence_valid)
    ).all()

    total_labeled = 0
    succ_cnt = 0
    partial_cnt = 0
    failed_cnt = 0
    unknown_cnt = 0
    ev_valid_cnt = 0

    for outcome, ev_valid, cnt in agg_rows:
        n = int(cnt)
        total_labeled += n
        if ev_valid:
            ev_valid_cnt += n
        if outcome == "成功":
            succ_cnt += n
        elif outcome == "部分成功":
            partial_cnt += n
        elif outcome == "失败":
            failed_cnt += n
        else:
            unknown_cnt += n

    failed_tasks = int(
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

    all_l1 = [ch for l2 in tree.level2 for ch in l2.children] + list(tree.other_bucket.children)
    if tree.excluded_cluster_ids and all_l1:
        # 存在人工 exclude 叠加层时，KPI 分子分母统一从有效簇集合汇总，保持与 scoring.py 口径一致
        active_convs = tree.total_conversations
        total_labeled = active_convs
        succ_cnt = sum(round(c.success_rate * c.size) for c in all_l1)
        partial_cnt = sum(round(c.partial_rate * c.size) for c in all_l1)
        unknown_cnt = sum(round(c.unknown_rate * c.size) for c in all_l1)
        failed_cnt = max(0, active_convs - succ_cnt - partial_cnt - unknown_cnt)
        dsat_weighted = sum(c.dsat_rate * c.size for c in all_l1)
        dsat_rate = round(dsat_weighted / active_convs, 6) if active_convs > 0 else 0.0
    elif all_l1:
        active_convs = tree.total_conversations
        dsat_weighted = sum(c.dsat_rate * c.size for c in all_l1)
        dsat_rate = round(dsat_weighted / active_convs, 6) if active_convs > 0 else 0.0
    else:
        active_convs = total_labeled
        dsat_rate = 0.0

    # 真实入库会话数（修复 CSV tabular 模式把消息行数误报为会话总数，以及采样模式口径误差）
    actual_conversations = int(
        db.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(Conversation.dataset_id == job.dataset_id)
        )
        or 0
    )

    kpis = OverviewKpis(
        total_conversations=total_labeled,
        success_rate=round(succ_cnt / total_labeled, 6) if total_labeled > 0 else 0.0,
        partial_rate=round(partial_cnt / total_labeled, 6) if total_labeled > 0 else 0.0,
        failure_rate=compute_failure_rate(failed_cnt, partial_cnt, total_labeled),
        unknown_rate=round(unknown_cnt / total_labeled, 6) if total_labeled > 0 else 0.0,
        dsat_rate=dsat_rate if all_l1 else compute_dsat_rate(0, total_labeled),
    )

    # 不满信号汇总与 Top 归属簇
    sig_totals: Counter[str] = Counter()
    sig_cluster_hits: dict[str, list[SignalClusterRef]] = {}
    for c in all_l1:
        for sig_name, hit_cnt in c.signal_breakdown.items():
            cnt_int = int(hit_cnt)
            if cnt_int <= 0:
                continue
            sig_totals[sig_name] += cnt_int
            sig_cluster_hits.setdefault(sig_name, []).append(
                SignalClusterRef(
                    cluster_id=c.id,
                    cluster_label=c.label,
                    count=cnt_int,
                )
            )

    dsat_denom = max(1, round(dsat_rate * max(1, active_convs)))
    signals_list: list[OverviewSignalItem] = []
    for sig_name, cnt in sig_totals.most_common(5):
        top_refs = sorted(
            sig_cluster_hits.get(sig_name, []),
            key=lambda r: (-r.count, r.cluster_id),
        )[:3]
        signals_list.append(
            OverviewSignalItem(
                signal=sig_name,
                count=cnt,
                share_of_total=round(cnt / max(1, total_labeled), 6),
                share_of_dsat=round(min(1.0, cnt / dsat_denom), 6),
                top_clusters=top_refs,
            )
        )

    # 脱敏统计（读 redaction_stats）
    rules_cfg = {r.id: r for r in get_redaction_rules(db)}
    r_stats = list(
        db.scalars(
            select(RedactionStat).where(RedactionStat.dataset_id == job.dataset_id)
        ).all()
    )
    redaction_rules: list[OverviewRedactionRule] = []
    total_redaction_hits = 0
    for rs in r_stats:
        total_redaction_hits += int(rs.hit_count)
        rule_meta = rules_cfg.get(rs.rule_id)
        redaction_rules.append(
            OverviewRedactionRule(
                rule_id=rs.rule_id,
                name=rule_meta.name if rule_meta else rs.rule_id,
                placeholder=rule_meta.placeholder if rule_meta else f"[{rs.rule_id}]",
                hit_count=int(rs.hit_count),
            )
        )
    redaction_rules.sort(key=lambda r: (-r.hit_count, r.rule_id))

    data_quality = OverviewDataQuality(
        row_total=(
            dataset.row_total
            if (dataset and dataset.row_total > 0)
            else (actual_conversations or total_labeled)
        ),
        row_skipped=dataset.row_skipped if dataset else 0,
        skip_reasons=dict(dataset.skip_reasons or {}) if dataset else {},
        invalid_label_count=failed_tasks,
        evidence_valid_rate=(
            round(ev_valid_cnt / total_labeled, 6) if total_labeled > 0 else 1.0
        ),
    )

    totals = OverviewTotals(
        conversations=actual_conversations if actual_conversations > 0 else total_labeled,
        effective_conversations=total_labeled - unknown_cnt,
        labeled=total_labeled,
        failed_tasks=failed_tasks,
        l2_count=tree.l2_count,
        l1_count=tree.l1_count,
    )

    return JobOverviewResponse(
        job_id=job_id,
        job_name=job.name,
        dataset_name=dataset.name if dataset else job.dataset_id,
        finished_at=job.finished_at,
        totals=totals,
        kpis=kpis,
        signals=signals_list,
        redactions=OverviewRedactions(
            total_hits=total_redaction_hits,
            rules=redaction_rules,
        ),
        data_quality=data_quality,
        map=_build_map_from_tree(db, job_id, tree),
        heatmap=_build_heatmap_from_tree(job_id, tree),
    )
