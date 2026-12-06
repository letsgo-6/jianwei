'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';
import { getJobStatusBadge, JobStrip } from '@/components/domain/job-strip';
import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import { listDatasets, type DatasetSummary } from '@/lib/api/datasets';
import { listJobs, type JobSummary } from '@/lib/api/jobs';
import { formatBytes, formatDateTime, formatNumber } from '@/lib/format';

const ACTIVE_JOB_STATUSES = new Set(['running', 'pending', 'paused_budget']);

export default function WorkbenchPage() {
  const router = useRouter();
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [dsRes, jobsRes] = await Promise.all([listDatasets(), listJobs()]);
      setDatasets(dsRes.items);
      setJobs(jobsRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : '没能读到工作台数据。');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const totalRows = datasets.reduce((acc, item) => acc + item.row_total, 0);
  const activeJobs = jobs.filter((job) => ACTIVE_JOB_STATUSES.has(job.status));
  const demoJob = jobs.find((job) => job.is_demo || job.id === 'demo') ?? null;

  return (
    <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
      {/* 页头 72px */}
      <header className="flex min-h-[72px] flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-xl font-semi text-ink">工作台</h1>
          <p className="mt-1 text-sm text-ink-muted tabular-nums">
            {loading
              ? '正在读取数据集与分析任务摘要'
              : `${formatNumber(jobs.length)} 个分析任务 · ${formatNumber(datasets.length)} 个数据集（共 ${formatNumber(totalRows)} 条记录）`}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Link
            href="/datasets"
            className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
          >
            查看数据集
          </Link>
          <Link
            href="/import"
            className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover active:bg-accent-pressed"
          >
            导入日志
          </Link>
        </div>
      </header>

      {/* 进行中任务条（04 §4.1） */}
      {activeJobs.length > 0 ? (
        <section className="mt-8 border-b border-line pb-8">
          <div className="flex h-12 items-center justify-between">
            <h2 className="text-base font-medium text-ink">进行中</h2>
            <span className="text-xs text-ink-muted tabular-nums">
              {formatNumber(activeJobs.length)} 个任务运行或待恢复
            </span>
          </div>
          <div className="space-y-3">
            {activeJobs.map((job) => (
              <JobStrip key={job.id} job={job} />
            ))}
          </div>
        </section>
      ) : null}

      {/* 分析记录区块 */}
      <section className="mt-8 border-b border-line pb-8">
        <div className="flex h-12 items-center justify-between">
          <div className="flex items-center gap-2">
            <h2 className="text-base font-medium text-ink">分析记录</h2>
            {!loading ? (
              <span className="text-xs text-ink-muted tabular-nums">
                {formatNumber(jobs.length)} 个
              </span>
            ) : null}
          </div>
        </div>

        {loading ? (
          <div className="space-y-2 py-2">
            <div className="h-12 rounded-sm bg-surface-sunken" />
            <div className="h-12 rounded-sm bg-surface-sunken" />
          </div>
        ) : jobs.length === 0 ? (
          <EmptyBlock
            title="还没有分析记录"
            description="先导入一份对话日志并在最后一步点击「开始分析」，即可在此查看实时进度与打标结果。"
            action={
              <Link
                href="/import"
                className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover"
              >
                导入日志并开始分析
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto rounded-sm border border-line bg-surface">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                  <th className="px-4 font-medium">任务名称</th>
                  <th className="px-4 font-medium">数据集</th>
                  <th className="px-4 font-medium">状态</th>
                  <th className="px-4 text-right font-medium">完成进度</th>
                  <th className="px-4 text-right font-medium">已花 / 预算</th>
                  <th className="px-4 text-right font-medium">创建时间</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => {
                  const badge = getJobStatusBadge(job.status);
                  const targetHref =
                    job.status === 'succeeded' ? `/jobs/${job.id}/overview` : `/jobs/${job.id}`;
                  return (
                    <tr
                      key={job.id}
                      onClick={() => router.push(targetHref)}
                      className="h-12 cursor-pointer border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                    >
                      <td className="px-4 font-medium text-ink">
                        <div className="flex items-center gap-2">
                          <Link
                            href={targetHref}
                            className="hover:text-accent hover:underline"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {job.name}
                          </Link>
                          {job.is_demo ? <StatusBadge variant="neutral">示例 · 只读</StatusBadge> : null}
                        </div>
                      </td>
                      <td className="px-4 text-ink-muted">{job.dataset_name}</td>
                      <td className="px-4">
                        <StatusBadge variant={badge.variant} dot={job.status === 'running'}>
                          {badge.label}
                        </StatusBadge>
                      </td>
                      <td className="px-4 text-right text-ink tabular-nums">
                        {formatNumber(job.done_conversations)} /{' '}
                        {formatNumber(job.total_conversations)}
                      </td>
                      <td className="px-4 text-right text-ink-muted tabular-nums">
                        ¥{job.cost_spent.toFixed(2)} / ¥{job.budget_cap.toFixed(2)}
                      </td>
                      <td className="px-4 text-right text-ink-muted tabular-nums">
                        {formatDateTime(job.created_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 数据集紧凑表格（04 §4.1） */}
      <section className="mt-8">
        <div className="flex h-12 items-center justify-between">
          <div className="flex items-center gap-2">
            <h2 className="text-base font-medium text-ink">数据集</h2>
            <span className="text-xs text-ink-muted tabular-nums">{formatNumber(datasets.length)} 个</span>
          </div>
          <Link
            href="/datasets"
            className="text-sm text-accent transition-colors duration-fast hover:text-accent-hover"
          >
            全部 →
          </Link>
        </div>

        {error ? (
          <div className="rounded-sm border border-danger bg-danger-wash px-4 py-3 text-sm text-danger">
            <span>没能读到你的数据集记录：{error}</span>
            <button
              type="button"
              onClick={() => void load()}
              className="ml-3 font-medium underline"
            >
              重试
            </button>
          </div>
        ) : loading ? (
          <div className="space-y-2 py-2">
            <div className="h-11 rounded-sm bg-surface-sunken" />
            <div className="h-11 rounded-sm bg-surface-sunken" />
            <div className="h-11 rounded-sm bg-surface-sunken" />
          </div>
        ) : datasets.length === 0 ? (
          <EmptyBlock
            title="还没有导入的数据集"
            description="支持 JSON / JSONL / CSV（单次最大 200MB），WildChat 中文子集可零手动映射识别。"
            action={
              <Link
                href="/import"
                className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
              >
                去导入
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto rounded-sm border border-line bg-surface">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                  <th className="px-4 font-medium">文件名</th>
                  <th className="px-4 font-medium">格式</th>
                  <th className="px-4 text-right font-medium">总记录</th>
                  <th className="px-4 text-right font-medium">跳过坏行</th>
                  <th className="px-4 text-right font-medium">文件大小</th>
                  <th className="px-4 text-right font-medium">导入时间</th>
                </tr>
              </thead>
              <tbody>
                {datasets.slice(0, 8).map((ds) => (
                  <tr
                    key={ds.id}
                    className="h-11 border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                  >
                    <td className="px-4 font-medium text-ink">{ds.name}</td>
                    <td className="px-4 font-mono text-xs uppercase text-ink-muted">
                      {ds.source_format}
                    </td>
                    <td className="px-4 text-right text-ink tabular-nums">
                      {formatNumber(ds.row_total)}
                    </td>
                    <td className="px-4 text-right text-ink-muted tabular-nums">
                      {formatNumber(ds.row_skipped)}
                    </td>
                    <td className="px-4 text-right text-ink-muted tabular-nums">
                      {formatBytes(ds.file_size)}
                    </td>
                    <td className="px-4 text-right text-ink-muted tabular-nums">
                      {formatDateTime(ds.created_at)}
                    </td>
                  </tr>
                ))}
                {demoJob ? (
                  <tr
                    onClick={() => router.push(`/jobs/${encodeURIComponent(demoJob.id)}/overview`)}
                    className="h-11 cursor-pointer border-t border-line bg-surface-sunken/50 text-sm hover:bg-surface-hover"
                  >
                    <td className="px-4 font-medium text-ink">示例报告</td>
                    <td className="px-4 font-mono text-xs text-ink-muted">只读</td>
                    <td colSpan={3} className="px-4 text-ink-muted">
                      客服对话样例 · {formatNumber(demoJob.total_conversations)} 条 · 只读
                    </td>
                    <td className="px-4 text-right font-medium text-accent">
                      <Link
                        href={`/jobs/${encodeURIComponent(demoJob.id)}/overview`}
                        onClick={(e) => e.stopPropagation()}
                        className="hover:underline"
                      >
                        查看 →
                      </Link>
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
