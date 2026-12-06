"""机会需求卡片 Markdown 导出渲染器（可直接粘贴飞书 / Notion，零外部依赖）。"""

from collections.abc import Sequence

from app.schemas.opportunities import OpportunityEvidenceRef, OpportunityRead


def _status_label_zh(status: str, ignore_reason: str | None = None) -> str:
    if status == "adopted":
        return "已采纳排期"
    if status == "ignored":
        return f"已忽略（原因：{ignore_reason or '未填写'}）"
    return "待决策"


def render_opportunity_markdown(
    *,
    rank: int,
    title: str,
    cluster_id: str,
    cluster_label: str,
    job_id: str,
    size: int,
    share: float,
    failure_rate: float,
    value_weight: float,
    dsat_coeff: float,
    score: float,
    problem: str,
    suggestions: Sequence[str],
    evidences: Sequence[OpportunityEvidenceRef] = (),
    status: str = "pending",
    ignore_reason: str | None = None,
) -> str:
    """将单张需求机会卡片渲染为规范 Markdown（含标题层级、指标表、人工判断标识与原文链接）。"""
    lines: list[str] = [
        f"## {rank}. {title}",
        "",
        f"- 所属意图簇：**{cluster_label}** · 决策状态：{_status_label_zh(status, ignore_reason)}",
        "",
        "| 指标 | 数值 | 口径说明 |",
        "|---|---|---|",
        f"| 覆盖会话数 | {size:,} | 当前有效簇规模 |",
        f"| 频次占比 (`share`) | {share * 100:.1f}% | 占全部有效会话比例 |",
        f"| 失败率 (`failure_rate`) | {failure_rate * 100:.1f}% | (失败 + 部分成功×0.5) / 总打标 |",
        f"| 业务价值权重 (`value_weight`) | {value_weight:.1f} | 二级大类预设权重（1–5） |",
        f"| 不满系数 (`dsat_coeff`) | {dsat_coeff:.2f} | 1 + 不满信号率（上限 2.0） |",
        (
            f"| **综合机会分 (`score`)** | **{score:.4f}** | "
            "`share × failure_rate × value_weight × dsat_coeff` |"
        ),
        "",
        "### 问题描述",
        "",
        problem,
        "",
        "### 改进方向",
        "",
    ]
    for sug in suggestions:
        lines.append(f"- **建议 · 需人工判断**：{sug}")

    if evidences:
        lines.extend(["", "### 代表原文证据", ""])
        for idx, ev in enumerate(evidences, start=1):
            href = f"/conversations/{ev.conversation_id}?job_id={job_id}&cluster_id={cluster_id}"
            quote = ev.evidence or ev.task_summary
            lines.append(
                f"{idx}. [{ev.source_id}]({href})（{ev.outcome}）：「{quote}」"
            )

    return "\n".join(lines).strip() + "\n"


def render_opportunities_batch_markdown(
    *,
    job_id: str,
    job_name: str,
    formula: str,
    active_profile: str,
    adopted_count: int,
    total_count: int,
    items: Sequence[OpportunityRead],
) -> str:
    """批量导出当前任务下排期候选需求卡片为完整 Markdown 报告。"""
    header = [
        f"# 改进机会清单 · {job_name}",
        "",
        f"- 任务编号：`{job_id}`",
        f"- 排序口径：**{active_profile}**（`{formula}`）",
        f"- 采纳情况：**已采纳 {adopted_count} / 共 {total_count} 项**",
        "",
        "---",
        "",
    ]
    sections = [
        render_opportunity_markdown(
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
        for item in items
    ]
    return "\n".join(header) + "\n---\n\n".join(sections)
