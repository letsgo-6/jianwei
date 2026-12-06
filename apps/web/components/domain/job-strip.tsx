'use client';

import Link from 'next/link';
import { ArrowRight } from 'lucide-react';

import type { JobSummary } from '../../lib/api/jobs';
import { StatusBadge, type BadgeVariant } from '../primitives/status-badge';

const STAGE_LABEL_MAP: Record<string, string> = {
  redact: '隐私脱敏验证',
  label: '逐条打标',
  embed: '向量化',
  cluster: '主题聚类',
  name: '簇命名与代表样本',
  score: '机会排序评分',
  evalgen: '评测集生成',
};

export function getJobStatusBadge(status: string): { variant: BadgeVariant; label: string } {
  switch (status) {
    case 'running':
      return { variant: 'accent', label: '分析中' };
    case 'pending':
      return { variant: 'neutral', label: '排队中' };
    case 'paused_budget':
      return { variant: 'warn', label: '预算暂停' };
    case 'succeeded':
      return { variant: 'success', label: '已完成' };
    case 'failed':
      return { variant: 'danger', label: '已失败' };
    case 'canceled':
      return { variant: 'neutral', label: '已取消' };
    default:
      return { variant: 'neutral', label: status };
  }
}

interface JobStripProps {
  job: JobSummary;
}

/** 首页「进行中」88px 横向任务条，点击进入任务监控台。 */
export function JobStrip({ job }: JobStripProps) {
  const badge = getJobStatusBadge(job.status);
  const stageText = job.stage_current
    ? STAGE_LABEL_MAP[job.stage_current] ?? job.stage_current
    : '准备中';
  const pct =
    job.total_conversations > 0
      ? Math.min(100, Math.round((job.done_conversations / job.total_conversations) * 100))
      : 0;

  return (
    <Link
      href={`/jobs/${job.id}`}
      className="group flex min-h-[88px] flex-col justify-center rounded-md border border-line bg-surface px-5 py-4 transition-colors hover:border-line-strong sm:flex-row sm:items-center sm:justify-between sm:gap-6"
    >
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="truncate text-base font-medium text-ink">{job.name}</span>
          <StatusBadge variant={badge.variant} dot={job.status === 'running'}>
            {badge.label}
          </StatusBadge>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-muted tabular-nums">
          <span>数据集：{job.dataset_name}</span>
          <span>当前阶段：{stageText}</span>
          <span>
            进度：{job.done_conversations} / {job.total_conversations} 条（{pct}%）
          </span>
        </div>
      </div>

      <div className="mt-3 flex shrink-0 items-center justify-between gap-5 sm:mt-0">
        <div className="text-right text-xs tabular-nums">
          <div className="font-medium text-ink">
            已花 ¥{job.cost_spent.toFixed(2)}
          </div>
          <div className="text-ink-muted">上限 ¥{job.budget_cap.toFixed(2)}</div>
        </div>
        <span className="inline-flex items-center gap-1 text-sm font-medium text-accent group-hover:underline">
          查看监控
          <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </span>
      </div>
    </Link>
  );
}
