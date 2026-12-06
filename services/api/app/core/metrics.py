"""全局唯一统计与机会分计算口径（供 L2 物化与 L3 只读叠加复用）。

遵循 01_开发架构_见微.md §9.2 口径定义：
- share = 该簇有效会话数（排除「无法判断」） / 全部有效会话数
- failure_rate = (失败 + 部分成功 * 0.5) / 该簇已打标会话数
- dsat_coeff = min(2.0, 1.0 + dsat_rate)
- opportunity_score = share^w1 * failure_rate^w2 * value_weight^w3 * dsat_coeff^w4
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


class LabelStatsLike(Protocol):
    """统计所需的最小标签字段协议。"""

    conversation_id: str
    outcome: str
    failure_types: list[str]
    signals: list[str]


@dataclass(frozen=True, slots=True)
class ClusterMetrics:
    """单簇完整统计指标快照。"""

    size: int
    effective_size: int
    share: float
    success_rate: float
    partial_rate: float
    failure_rate: float
    unknown_rate: float
    dsat_rate: float
    dsat_coeff: float
    signal_breakdown: dict[str, int]
    failure_breakdown: dict[str, int]
    value_weight: float = 3.0


def compute_share(effective_size: int, total_effective_conversations: int) -> float:
    """计算频次占比（分母排除「无法判断」）。"""
    if total_effective_conversations <= 0 or effective_size <= 0:
        return 0.0
    return round(effective_size / total_effective_conversations, 6)


def compute_failure_rate(failed_count: int, partial_count: int, total_labeled: int) -> float:
    """计算失败率：(失败 + 部分成功×0.5) / 已打标数。"""
    if total_labeled <= 0:
        return 0.0
    return round((failed_count + 0.5 * partial_count) / total_labeled, 6)


def compute_dsat_rate(dsat_count: int, total_labeled: int) -> float:
    """计算不满信号率（出现任意不满信号即计入）。"""
    if total_labeled <= 0:
        return 0.0
    return round(dsat_count / total_labeled, 6)


def compute_dsat_coeff(dsat_rate: float) -> float:
    """计算不满系数：1 + dsat_rate，上限 2.0。"""
    return round(min(2.0, 1.0 + max(0.0, dsat_rate)), 6)


def compute_opportunity_score(
    *,
    share: float,
    failure_rate: float,
    value_weight: float,
    dsat_coeff: float,
    w1: float = 1.0,
    w2: float = 1.0,
    w3: float = 1.0,
    w4: float = 1.0,
) -> float:
    """按四维指数模型计算机会优先级分。"""
    if share <= 0 or failure_rate <= 0 or value_weight <= 0 or dsat_coeff <= 0:
        return 0.0
    score = (share**w1) * (failure_rate**w2) * (value_weight**w3) * (dsat_coeff**w4)
    return round(float(score), 6)


def compute_cluster_metrics(
    labels: Sequence[LabelStatsLike],
    *,
    total_effective_conversations: int,
    value_weight: float = 3.0,
) -> ClusterMetrics:
    """根据簇内打标列表按统一口径一次性汇总全部统计指标。"""
    size = len(labels)
    if size == 0:
        return ClusterMetrics(
            size=0,
            effective_size=0,
            share=0.0,
            success_rate=0.0,
            partial_rate=0.0,
            failure_rate=0.0,
            unknown_rate=0.0,
            dsat_rate=0.0,
            dsat_coeff=1.0,
            signal_breakdown={},
            failure_breakdown={},
            value_weight=value_weight,
        )

    succ = 0
    partial = 0
    failed = 0
    unknown = 0
    dsat = 0
    sig_counter: Counter[str] = Counter()
    fail_counter: Counter[str] = Counter()

    for lb in labels:
        if lb.outcome == "成功":
            succ += 1
        elif lb.outcome == "部分成功":
            partial += 1
        elif lb.outcome == "失败":
            failed += 1
        else:
            unknown += 1

        if lb.signals:
            dsat += 1
            for s in lb.signals:
                sig_counter[str(s)] += 1
        for f in lb.failure_types or []:
            fail_counter[str(f)] += 1

    effective_size = size - unknown
    dsat_r = compute_dsat_rate(dsat, size)
    return ClusterMetrics(
        size=size,
        effective_size=effective_size,
        share=compute_share(effective_size, total_effective_conversations),
        success_rate=round(succ / size, 6),
        partial_rate=round(partial / size, 6),
        failure_rate=compute_failure_rate(failed, partial, size),
        unknown_rate=round(unknown / size, 6),
        dsat_rate=dsat_r,
        dsat_coeff=compute_dsat_coeff(dsat_r),
        signal_breakdown=dict(sig_counter.most_common()),
        failure_breakdown=dict(fail_counter.most_common()),
        value_weight=value_weight,
    )
