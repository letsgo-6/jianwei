'use client';

import { Check, Copy, Download, ExternalLink, RotateCcw, Sparkles, X } from 'lucide-react';
import Link from 'next/link';
import { useState, memo } from 'react';

import { StatusBadge } from '@/components/primitives/status-badge';
import { generateJobEvalCases } from '@/lib/api/evalcases';
import {
  getOpportunityExportUrl,
  type OpportunityRead,
  type OpportunityStatus,
} from '@/lib/api/opportunities';

const IGNORE_REASON_PRESETS = [
  '短期规划外（排期延后）',
  '已知问题，修复已在发布中',
  '归属外部系统限制',
  '业务价值暂低于优先级阈值',
] as const;

const CIRCLED_NUMS = ['①', '②', '③', '④', '⑤'] as const;

interface OpportunityCardProps {
  opportunity: OpportunityRead;
  displayRank: number;
  displayScore: number;
  isPrimaryAction?: boolean;
  submitting?: boolean;
  readOnly?: boolean;
  onDecide: (
    opportunityId: string,
    status: OpportunityStatus,
    ignoreReason?: string | null,
  ) => Promise<void>;
}

/**
 * 机会排序单张需求卡片（遵循 04_设计规格_见微.md §5.4 与 §8.2）。
 * 正常态 / 已采纳态 / 已忽略态（44px 单行折叠，禁用 opacity）三种视觉状态，建议前强制带『建议 · 需人工判断』徽标（无冒号）。
 */
export const OpportunityCard = memo(function OpportunityCard({
  opportunity,
  displayRank,
  displayScore,
  isPrimaryAction = false,
  submitting = false,
  readOnly = false,
  onDecide,
}: OpportunityCardProps) {
  const [ignoreOpen, setIgnoreOpen] = useState(false);
  const [ignoreReason, setIgnoreReason] = useState('');
  const [ignoreError, setIgnoreError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [evalGenBusy, setEvalGenBusy] = useState(false);
  const [evalGenResult, setEvalGenResult] = useState<string | null>(null);

  const isAdopted = opportunity.status === 'adopted';
  const isIgnored = opportunity.status === 'ignored';

  const handleGenerateEvalCases = async () => {
    setEvalGenBusy(true);
    setEvalGenResult(null);
    try {
      const res = await generateJobEvalCases(opportunity.job_id, {
        opportunity_id: opportunity.id,
        max_cases: 50,
      });
      setEvalGenResult(`+${res.created_count} 用例`);
    } catch {
      setEvalGenResult('生成失败');
    } finally {
      setEvalGenBusy(false);
    }
  };

  const handleCopyMarkdown = async () => {
    const mdText = opportunity.card_md || `# ${opportunity.title}\n\n${opportunity.problem}`;
    try {
      await navigator.clipboard.writeText(mdText);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // 忽略剪贴板权限拒绝，用户仍可点击下载 .md
    }
  };

  const handleIgnoreSubmit = async () => {
    const trimmed = ignoreReason.trim();
    if (!trimmed) {
      setIgnoreError('请填写或选择忽略原因后再提交');
      return;
    }
    setIgnoreError(null);
    await onDecide(opportunity.id, 'ignored', trimmed);
    setIgnoreOpen(false);
    setIgnoreReason('');
  };

  const cardSurfaceCls = isAdopted
    ? 'border-line-strong bg-surface-sunken'
    : isIgnored
      ? 'border-line bg-surface-sunken'
      : 'border-line bg-surface hover:border-line-strong';

  const { share, failure_rate: failureRate, value_weight: valueWeight, dsat_coeff: dsatCoeff } =
    opportunity.components;

  if (isIgnored) {
    return (
      <article
        className={`flex h-row-compact items-center justify-between gap-3 rounded-sm border px-4 ${cardSurfaceCls}`}
        data-opportunity-id={opportunity.id}
        data-status={opportunity.status}
      >
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <span className="shrink-0 font-mono text-xs font-medium text-ink-muted tabular-nums">
            #{displayRank}
          </span>
          <StatusBadge variant="neutral">已忽略</StatusBadge>
          <h3 className="truncate text-sm font-medium text-ink-muted">
            {opportunity.title}
          </h3>
          {opportunity.ignore_reason ? (
            <span className="hidden truncate text-xs text-ink-muted md:inline">
              · 原因：{opportunity.ignore_reason}
            </span>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-3">
          <span className="font-mono text-xs text-ink-muted tabular-nums">
            {displayScore.toFixed(4)}
          </span>
          {readOnly ? (
            <span className="text-xs text-ink-muted">示例只读</span>
          ) : (
            <button
              type="button"
              disabled={submitting}
              aria-disabled={submitting}
              onClick={() => void onDecide(opportunity.id, 'pending', null)}
              className="inline-flex h-[28px] items-center gap-1 rounded-sm border border-line-strong bg-surface px-2.5 text-xs font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
            >
              <RotateCcw className="h-3 w-3" aria-hidden="true" />
              恢复待定
            </button>
          )}
        </div>
      </article>
    );
  }

  return (
    <article
      className={`rounded-sm border px-5 py-4 transition-all duration-200 ${cardSurfaceCls}`}
      data-opportunity-id={opportunity.id}
      data-status={opportunity.status}
    >
      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        {/* 左栏：序位号与综合分 */}
        <div className="flex shrink-0 items-baseline justify-between gap-3 border-b border-line pb-2 md:w-24 md:flex-col md:border-b-0 md:border-r md:pb-0 md:pr-4">
          <div>
            <div className="font-mono text-xl font-semi text-ink tabular-nums">
              #{displayRank}
            </div>
            <div className="mt-0.5 text-[11px] text-ink-muted">
              共 {opportunity.size.toLocaleString('zh-CN')} 条
            </div>
          </div>
          <div className="text-right md:mt-2 md:text-left">
            <div className="text-[11px] text-ink-muted">综合分</div>
            <div className="font-mono text-sm font-semi text-accent tabular-nums">
              {displayScore.toFixed(4)}
            </div>
          </div>
        </div>

        {/* 中栏：标题、问题描述、带人工判断徽标的改进建议、四维拆解与证据入口 */}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            {isAdopted ? <StatusBadge variant="success">已采纳</StatusBadge> : null}
            {opportunity.cluster_adjusted ? (
              <StatusBadge variant="neutral">已联动合并簇</StatusBadge>
            ) : null}
            {opportunity.parent_label ? (
              <span className="rounded-xs bg-surface-sunken px-2 py-0.5 text-xs text-ink-muted">
                {opportunity.parent_label} / {opportunity.cluster_label}
              </span>
            ) : (
              <span className="rounded-xs bg-surface-sunken px-2 py-0.5 text-xs text-ink-muted">
                {opportunity.cluster_label}
              </span>
            )}
            <Link
              href={`/jobs/${encodeURIComponent(opportunity.job_id)}/clusters/${encodeURIComponent(opportunity.cluster_id)}`}
              className="inline-flex items-center gap-1 text-xs text-accent hover:text-accent-hover"
            >
              簇详情
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </Link>
          </div>

          <h3 className="mt-2 font-display text-lg font-medium text-ink">
            {opportunity.title}
          </h3>

          <p className="mt-1.5 text-sm leading-relaxed text-ink-muted">
            {opportunity.problem}
          </p>

          {/* 改进建议：UI 强规范（徽标后直接空一格接建议，不使用冒号） */}
          <ul className="mt-3 space-y-1.5">
            {opportunity.suggestions.map((suggestion, idx) => (
              <li key={`${opportunity.id}-sug-${idx}`} className="text-sm leading-6 text-ink">
                <StatusBadge variant="judgment">建议 · 需人工判断</StatusBadge>{' '}
                <span>{suggestion}</span>
              </li>
            ))}
          </ul>

          {/* 公式拆解条与原文证据入口 */}
          <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-xs text-ink-muted">
            <div className="font-mono tabular-nums">
              占比 {(share * 100).toFixed(1)}% · 失败 {(failureRate * 100).toFixed(1)}% · 价值{' '}
              {valueWeight.toFixed(1)} · 不满 ×{dsatCoeff.toFixed(2)}
            </div>

            {opportunity.evidence_conversations.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-ink-muted">证据：</span>
                {opportunity.evidence_conversations.map((ev, idx) => (
                  <Link
                    key={ev.conversation_id}
                    href={`/conversations/${encodeURIComponent(ev.conversation_id)}?job_id=${encodeURIComponent(opportunity.job_id)}&cluster_id=${encodeURIComponent(opportunity.cluster_id)}&from=opportunities`}
                    title={ev.task_summary || ev.source_id}
                    className="inline-flex items-center gap-1 rounded-xs border border-line bg-surface-sunken px-1.5 py-0.5 font-mono text-xs text-accent hover:border-accent-line hover:bg-accent-wash"
                  >
                    <span>{CIRCLED_NUMS[idx] ?? `#${idx + 1}`}</span>
                    <span className="max-w-[110px] truncate">{ev.source_id}</span>
                  </Link>
                ))}
              </div>
            ) : null}
          </div>
        </div>

        {/* 右栏：采纳 / 忽略 / 导出 */}
        <div className="flex shrink-0 flex-row flex-wrap items-center gap-2 border-t border-line pt-3 md:w-36 md:flex-col md:items-stretch md:border-l md:border-t-0 md:pl-4 md:pt-0">
          {readOnly ? (
            <span className="text-[13px] leading-snug text-ink-muted">
              示例报告不支持此操作
            </span>
          ) : (
            <>
              {isAdopted ? (
                <>
                  <button
                    type="button"
                    disabled={submitting}
                    aria-disabled={submitting}
                    onClick={() => void onDecide(opportunity.id, 'pending', null)}
                    className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                  >
                    <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                    撤回为待定
                  </button>
                  <button
                    type="button"
                    disabled={evalGenBusy}
                    aria-disabled={evalGenBusy}
                    onClick={() => void handleGenerateEvalCases()}
                    className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-accent bg-accent-wash px-3 text-xs font-medium text-accent hover:bg-accent hover:text-ink-inverse disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                  >
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                    {evalGenBusy ? '生成中…' : evalGenResult ? evalGenResult : '生成评测用例'}
                  </button>
                  {evalGenResult && evalGenResult !== '生成失败' ? (
                    <Link
                      href={`/jobs/${encodeURIComponent(opportunity.job_id)}/evals`}
                      className="text-center text-[11px] font-medium text-accent hover:underline"
                    >
                      去审核工作台 →
                    </Link>
                  ) : null}
                </>
              ) : (
                <button
                  type="button"
                  disabled={submitting}
                  aria-disabled={submitting}
                  onClick={() => void onDecide(opportunity.id, 'adopted', null)}
                  className={
                    isPrimaryAction
                      ? 'inline-flex h-8 items-center justify-center gap-1.5 rounded-sm bg-accent px-3 text-xs font-medium text-ink-inverse hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled'
                      : 'inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-accent bg-surface px-3 text-xs font-medium text-accent hover:bg-accent-wash disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled'
                  }
                >
                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                  采纳
                </button>
              )}

              <button
                type="button"
                disabled={submitting}
                aria-disabled={submitting}
                onClick={() => {
                  setIgnoreError(null);
                  setIgnoreOpen((prev) => !prev);
                }}
                className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                忽略
              </button>
            </>
          )}

          <button
            type="button"
            onClick={() => void handleCopyMarkdown()}
            className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-line bg-surface-sunken px-3 text-xs font-medium text-ink-muted hover:text-ink"
          >
            <Copy className="h-3.5 w-3.5" aria-hidden="true" />
            {copied ? '已复制 MD' : '复制 MD'}
          </button>

          <a
            href={getOpportunityExportUrl(opportunity.id)}
            download
            className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-line bg-surface-sunken px-3 text-xs font-medium text-ink-muted hover:text-ink"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            导出 .md
          </a>
        </div>
      </div>

      {/* 忽略原因填写框（B6 强约束：原因必填，空则拒绝提交） */}
      {ignoreOpen ? (
        <div className="mt-4 rounded-sm border border-line-strong bg-paper p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink">
              忽略原因（必填，提交后记录并移至列表末尾）
            </span>
            <div className="flex flex-wrap gap-1.5">
              {IGNORE_REASON_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => {
                    setIgnoreReason(preset);
                    setIgnoreError(null);
                  }}
                  className="rounded-xs border border-line bg-surface px-2 py-0.5 text-[11px] text-ink-muted hover:border-line-strong hover:text-ink"
                >
                  {preset}
                </button>
              ))}
            </div>
          </div>

          <div className="mt-2.5 flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              value={ignoreReason}
              onChange={(e) => {
                setIgnoreReason(e.target.value);
                if (e.target.value.trim()) setIgnoreError(null);
              }}
              placeholder="例如：下季度统一改造支付网关，当前暂不立项"
              className="h-8 flex-1 rounded-sm border border-line-strong bg-surface px-3 text-xs text-ink placeholder:text-ink-disabled"
            />
            <div className="flex gap-2">
              <button
                type="button"
                disabled={submitting}
                aria-disabled={submitting}
                onClick={() => void handleIgnoreSubmit()}
                className="inline-flex h-8 items-center rounded-sm bg-danger px-3 text-xs font-medium text-ink-inverse hover:opacity-90 disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                确认忽略
              </button>
              <button
                type="button"
                onClick={() => {
                  setIgnoreOpen(false);
                  setIgnoreError(null);
                }}
                className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs text-ink-muted hover:text-ink"
              >
                取消
              </button>
            </div>
          </div>

          {ignoreError ? (
            <p className="mt-1.5 text-xs text-danger">{ignoreError}</p>
          ) : null}
        </div>
      ) : null}
    </article>
  );
});
