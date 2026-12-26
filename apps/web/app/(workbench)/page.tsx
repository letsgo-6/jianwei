'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { getJobStatusBadge, JobStrip } from '@/components/domain/job-strip';
import { StartAnalysisDrawer } from '@/components/domain/start-analysis-drawer';
import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import { listDatasets, type DatasetSummary } from '@/lib/api/datasets';
import { getJobOverview, type JobOverviewResponse } from '@/lib/api/insights';
import { formatDurationZh, listJobs, type JobSummary } from '@/lib/api/jobs';
import { formatBytes, formatDateTime, formatNumber } from '@/lib/format';

const ACTIVE_JOB_STATUSES = new Set(['running', 'pending', 'paused_budget']);

export default function WorkbenchPage() {
  const router = useRouter();
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [leadOverview, setLeadOverview] = useState<JobOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerDatasetId, setDrawerDatasetId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [dsRes, jobsRes] = await Promise.all([listDatasets(), listJobs()]);
      setDatasets(dsRes.items);
      setJobs(jobsRes.items);

      const candidate =
        jobsRes.items.find((j) => !j.is_demo && j.id !== 'demo' && j.status === 'succeeded') ??
        jobsRes.items.find((j) => j.status === 'succeeded') ??
        null;
      if (candidate) {
        try {
          const ov = await getJobOverview(candidate.id);
          setLeadOverview(ov);
        } catch {
          setLeadOverview(null);
        }
      } else {
        setLeadOverview(null);
      }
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

  const leadJob = useMemo(() => {
    if (!leadOverview) return null;
    return jobs.find((j) => j.id === leadOverview.job_id) ?? null;
  }, [jobs, leadOverview]);

  const readyDatasets = useMemo(
    () => datasets.filter((d) => (d.committed_conversations ?? d.row_total) > 0),
    [datasets],
  );

  const handleOpenNewAnalysis = (datasetId?: string | null) => {
    if (readyDatasets.length === 0) {
      router.push('/import');
      return;
    }
    setDrawerDatasetId(datasetId ?? null);
    setDrawerOpen(true);
  };

  return (
    <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
      {/* 页头 72px（04 §4.1：次按钮「导入日志」+ 主按钮「开始新分析」） */}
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
            href="/import"
            className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
          >
            导入日志
          </Link>
          <button
            type="button"
            onClick={() => handleOpenNewAnalysis(null)}
            className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover active:bg-accent-pressed"
          >
            开始新分析
          </button>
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

      {/* 最近一份报告 LeadReport 焦点摘要块（04 §4.1：4 个 40px 衬线大数字 + 确定性导语） */}
      {leadJob && leadOverview ? (
        <section className="mt-8 border-b border-line pb-8">
          <div className="flex h-12 items-center justify-between gap-4">
            <h2 className="text-base font-medium text-ink">最近一份报告</h2>
            <span className="text-xs text-ink-muted tabular-nums">
              {leadJob.finished_at ? `${formatDateTime(leadJob.finished_at)} · ` : ''}
              {formatNumber(leadOverview.kpis.total_conversations)} 条会话
            </span>
          </div>

          <div
            role="link"
            tabIndex={0}
            onClick={() => router.push(`/jobs/${encodeURIComponent(leadJob.id)}/overview`)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                router.push(`/jobs/${encodeURIComponent(leadJob.id)}/overview`);
              }
            }}
            className="min-h-[160px] cursor-pointer rounded-md border border-line bg-surface p-6 transition-colors duration-fast hover:border-line-strong"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="text-sm font-medium text-ink">{leadJob.name}</span>
                <span className="text-xs text-ink-muted">· {leadOverview.dataset_name}</span>
                {leadJob.is_demo ? <StatusBadge variant="neutral">示例 · 只读</StatusBadge> : null}
              </div>
              <Link
                href={`/jobs/${encodeURIComponent(leadJob.id)}/overview`}
                onClick={(e) => e.stopPropagation()}
                className="text-sm font-medium text-accent hover:underline"
              >
                阅读报告 →
              </Link>
            </div>

            <div className="mt-5 grid grid-cols-2 gap-6 md:grid-cols-4">
              <div>
                <div className="font-display text-3xl font-semi text-ink tabular-nums">
                  {(leadOverview.kpis.success_rate * 100).toFixed(1)}%
                </div>
                <div className="mt-1 text-xs text-ink-muted">成功率</div>
              </div>
              <div>
                <div className="font-display text-3xl font-semi text-ink tabular-nums">
                  {(leadOverview.kpis.failure_rate * 100).toFixed(1)}%
                </div>
                <div className="mt-1 text-xs text-ink-muted">失败率</div>
              </div>
              <div>
                <div className="font-display text-3xl font-semi text-ink tabular-nums">
                  {(leadOverview.kpis.dsat_rate * 100).toFixed(1)}%
                </div>
                <div className="mt-1 text-xs text-ink-muted">不满信号</div>
              </div>
              <div>
                <div className="font-display text-3xl font-semi text-ink tabular-nums">
                  ¥{leadJob.cost_spent.toFixed(2)}
                </div>
                <div className="mt-1 text-xs text-ink-muted">分析成本</div>
              </div>
            </div>

            <p className="mt-5 border-t border-line pt-4 font-display text-lg text-ink tabular-nums">
              {leadOverview.map.headline}
            </p>
          </div>
        </section>
      ) : null}

      {/* 分析记录区块（补齐失败率与耗时列） */}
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
                  <th className="px-4 text-right font-medium">失败率</th>
                  <th className="px-4 text-right font-medium">耗时</th>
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
                        {job.failure_rate != null
                          ? `${(job.failure_rate * 100).toFixed(1)}%`
                          : '—'}
                      </td>
                      <td className="px-4 text-right text-ink-muted tabular-nums">
                        {job.duration_sec != null ? formatDurationZh(job.duration_sec) : '—'}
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

      {/* 数据集紧凑表格（04 §4.1：行内提供「发起分析」操作） */}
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
            <div className="h-row-compact rounded-sm bg-surface-sunken" />
            <div className="h-row-compact rounded-sm bg-surface-sunken" />
            <div className="h-row-compact rounded-sm bg-surface-sunken" />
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
                  <th className="px-4 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {datasets.slice(0, 8).map((ds) => {
                  const committedCount = ds.committed_conversations ?? ds.row_total;
                  const isCommitted = committedCount > 0;
                  return (
                    <tr
                      key={ds.id}
                      className="h-row-compact border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                    >
                      <td className="px-4 font-medium text-ink">
                        <div className="flex items-center gap-2">
                          <span>{ds.name}</span>
                          {!isCommitted ? <StatusBadge variant="neutral">待入库草稿</StatusBadge> : null}
                        </div>
                      </td>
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
                      <td className="px-4 text-right">
                        {isCommitted ? (
                          <button
                            type="button"
                            onClick={() => handleOpenNewAnalysis(ds.id)}
                            className="text-xs font-medium text-accent hover:underline"
                          >
                            发起分析
                          </button>
                        ) : (
                          <Link
                            href="/import"
                            className="text-xs font-medium text-ink-muted hover:text-ink hover:underline"
                          >
                            去入库
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {demoJob ? (
                  <tr
                    onClick={() => router.push(`/jobs/${encodeURIComponent(demoJob.id)}/overview`)}
                    className="h-row-compact cursor-pointer border-t border-line bg-surface-sunken text-sm hover:bg-surface-hover"
                  >
                    <td className="px-4 font-medium text-ink">示例报告</td>
                    <td className="px-4 font-mono text-xs text-ink-muted">只读</td>
                    <td colSpan={4} className="px-4 text-ink-muted">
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

      <StartAnalysisDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        datasets={datasets}
        initialDatasetId={drawerDatasetId}
      />
    </div>
  );
}
