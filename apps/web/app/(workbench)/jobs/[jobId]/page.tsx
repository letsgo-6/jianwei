'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { ChevronDown, ChevronRight, Info, RefreshCw } from 'lucide-react';
import { useEffect, useState } from 'react';

import { CostBar } from '@/components/domain/cost-bar';
import { StageTimeline } from '@/components/domain/stage-timeline';
import { getEffectiveClusters, type EffectiveClusterTreeResponse } from '@/lib/api/clusters';
import { cancelJob, formatDurationZh, resumeJob } from '@/lib/api/jobs';
import { useJobProgressContext } from '@/lib/hooks/use-job-progress';

const STAGE_HEADING_MAP: Record<string, string> = {
  redact: '正在校验隐私脱敏边界',
  label: '正在逐条抽取会话结构化标签',
  embed: '正在生成语义向量',
  cluster: '正在进行主题聚类',
  name: '正在提炼簇名称与代表样本',
  score: '正在计算机会优先级',
  evalgen: '正在生成评测集',
};

function getHeroHeading(status: string, stageCurrent: string | null): string {
  if (status === 'succeeded') {
    return '本轮打标流水线已完成';
  }
  if (status === 'paused_budget') {
    return '已触达预算上限并暂停';
  }
  if (status === 'canceled') {
    return '分析任务已手动取消';
  }
  if (status === 'failed') {
    return '分析过程遇到异常中断';
  }
  if (stageCurrent && STAGE_HEADING_MAP[stageCurrent]) {
    return STAGE_HEADING_MAP[stageCurrent];
  }
  return '任务正在排队启动';
}

function getHeroSubtitle(
  status: string,
  etaSec: number | null,
  doneCount: number,
  totalCount: number,
  failedCount: number,
): string {
  if (status === 'succeeded') {
    return `共完成 ${doneCount} / ${totalCount} 条会话打标${failedCount > 0 ? `，其中 ${failedCount} 条无效样本已自动隔离` : ''}。`;
  }
  if (status === 'paused_budget') {
    return `已完成 ${doneCount} / ${totalCount} 条并持久化落库；提高预算上限即可从断点续跑。`;
  }
  if (status === 'canceled') {
    return `已保留取消前完成的 ${doneCount} 条打标结果，可随时从中断处继续。`;
  }
  if (status === 'failed') {
    return `已完成 ${doneCount} / ${totalCount} 条；可查看下方日志并在恢复后从中断处继续。`;
  }
  if (etaSec != null && etaSec >= 0) {
    return `预计还需 ${formatDurationZh(etaSec)} · 已完成 ${doneCount} / ${totalCount} 条`;
  }
  return `已完成 ${doneCount} / ${totalCount} 条，正在实时计算剩余耗时…`;
}

export default function JobMonitorPage() {
  const params = useParams<{ jobId: string }>();
  const jobId = params?.jobId ?? '';
  const { job, loading, error, connectionMode, refresh } = useJobProgressContext(jobId);

  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [newBudgetCap, setNewBudgetCap] = useState<string>('');
  const [logsExpanded, setLogsExpanded] = useState(false);
  const [clusterSummary, setClusterSummary] = useState<EffectiveClusterTreeResponse | null>(null);

  useEffect(() => {
    if (job && !newBudgetCap) {
      const suggested = Math.max(job.budget_cap * 1.5, job.cost_spent + 10);
      setNewBudgetCap(suggested.toFixed(2));
    }
  }, [job, newBudgetCap]);

  useEffect(() => {
    if (!job || job.status !== 'succeeded') {
      return;
    }
    let cancelled = false;
    void getEffectiveClusters(jobId)
      .then((res) => {
        if (!cancelled) {
          setClusterSummary(res);
        }
      })
      .catch(() => {
        // 仅跑 label 阶段时允许暂无簇树
      });
    return () => {
      cancelled = true;
    };
  }, [job, jobId]);

  if (loading && !job) {
    return (
      <div className="space-y-4 py-8">
        <div className="h-8 w-80 rounded-sm bg-surface-sunken" />
        <div className="h-4 w-56 rounded-sm bg-surface-sunken" />
        <div className="mt-6 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,720px)_320px]">
          <div className="h-96 rounded-md border border-line bg-surface" />
          <div className="h-64 rounded-md border border-line bg-surface" />
        </div>
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="max-w-reading-col rounded-md border border-line bg-surface p-8">
        <h2 className="font-display text-xl font-semi text-ink">无法加载任务详情</h2>
        <p className="mt-2 text-sm text-ink-muted">{error || '未找到对应的分析任务。'}</p>
        <div className="mt-6 flex items-center gap-3">
          <button
            type="button"
            onClick={() => void refresh()}
            className="inline-flex h-9 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            重试加载
          </button>
          <Link
            href="/"
            className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
          >
            返回工作台
          </Link>
        </div>
      </div>
    );
  }

  const labelStage = job.stages.find((s) => s.stage_key === 'label') ?? job.stages[0];
  const doneCount = labelStage?.done ?? 0;
  const totalCount = labelStage?.total ?? 0;
  const failedCount = labelStage?.failed ?? 0;

  const isRunning = job.status === 'running' || job.status === 'pending';
  const isPausedBudget = job.status === 'paused_budget';
  const isResumable = job.status === 'canceled' || job.status === 'failed';

  async function handleCancel() {
    setActionBusy(true);
    setActionError(null);
    try {
      await cancelJob(jobId);
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '取消任务失败');
    } finally {
      setActionBusy(false);
    }
  }

  async function handleResume(withBudget?: number) {
    setActionBusy(true);
    setActionError(null);
    try {
      await resumeJob(jobId, withBudget);
      await refresh();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '继续执行失败');
    } finally {
      setActionBusy(false);
    }
  }

  const connectionLabel =
    connectionMode === 'sse'
      ? '实时推送中'
      : connectionMode === 'polling'
        ? '10 秒轮询兜底中'
        : '已结束监听';

  return (
    <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-[minmax(0,720px)_320px]">
      {/* 左主栏：720px 当前阶段标题 + 预计时长 + 7 阶段时间线 */}
      <section className="space-y-6">
        <div className="space-y-2">
          <h2 className="font-display text-2xl font-semi text-ink">
            {getHeroHeading(job.status, job.stage_current)}
          </h2>
          <p className="text-sm text-ink-muted tabular-nums">
            {getHeroSubtitle(job.status, job.eta_sec, doneCount, totalCount, failedCount)}
          </p>
        </div>

        <StageTimeline stages={job.stages} />

        {/* 任务级错误详情 */}
        {job.error ? (
          <div className="rounded-md border border-line bg-danger-wash p-4 text-sm text-danger">
            <p className="font-medium">异常信息</p>
            <p className="mt-1 text-xs">
              {String(job.error.message ?? JSON.stringify(job.error))}
            </p>
          </div>
        ) : null}

        {/* 可折叠事件日志 */}
        <div className="rounded-md border border-line bg-surface">
          <button
            type="button"
            onClick={() => setLogsExpanded((prev) => !prev)}
            className="flex w-full items-center justify-between px-4 py-3 text-left text-sm font-medium text-ink hover:bg-surface-hover"
          >
            <span className="inline-flex items-center gap-2">
              {logsExpanded ? (
                <ChevronDown className="h-4 w-4 text-ink-muted" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-4 w-4 text-ink-muted" aria-hidden="true" />
              )}
              事件日志
              <span className="text-xs font-regular text-ink-muted tabular-nums">
                （{job.recent_logs.length} 条 · {connectionLabel}）
              </span>
            </span>
          </button>

          {logsExpanded ? (
            <div className="border-t border-line bg-surface-sunken px-4 py-3">
              {job.recent_logs.length === 0 ? (
                <p className="text-xs text-ink-muted">暂无运行日志。</p>
              ) : (
                <ul className="max-h-72 space-y-1.5 overflow-y-auto font-mono text-xs">
                  {job.recent_logs.map((log, idx) => (
                    <li key={`${log.ts}-${idx}`} className="flex items-start gap-2.5">
                      <span className="shrink-0 text-ink-muted tabular-nums">
                        {new Date(log.ts).toLocaleTimeString('zh-CN', { hour12: false })}
                      </span>
                      <span
                        className={
                          log.level === 'error'
                            ? 'text-danger'
                            : log.level === 'warn'
                              ? 'text-warn-text'
                              : 'text-ink'
                        }
                      >
                        {log.message}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}
        </div>
      </section>

      {/* 右侧 Sticky 320px 边栏：费用进度 + 说明盒 + 操作按钮 */}
      <aside className="sticky top-28 space-y-5">
        <div className="rounded-md border border-line bg-surface p-5 space-y-5">
          <div>
            <h3 className="text-sm font-medium text-ink">费用与预算</h3>
            <p className="mt-0.5 text-xs text-ink-muted">
              当前仅统计已完成并落库的处理单元，续跑不重复计费
            </p>
          </div>

          <CostBar
            spent={job.cost_spent}
            cap={job.budget_cap}
            estimated={job.cost_estimated}
          />

          <div className="rounded-sm bg-surface-sunken p-3.5 text-xs text-ink-muted">
            <div className="flex items-start gap-2">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
              <div>
                <p className="font-medium text-ink">可以关闭这个页面</p>
                <p className="mt-1 leading-relaxed">
                  任务会在本地后台持续执行并逐条持久化进度；即使重启服务，也能从断点自动续跑。
                </p>
              </div>
            </div>
          </div>

          {actionError ? (
            <p className="rounded-xs bg-danger-wash px-3 py-2 text-xs text-danger">{actionError}</p>
          ) : null}

          <div className="space-y-3 pt-1">
            {isRunning ? (
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => void handleCancel()}
                className="inline-flex h-9 w-full items-center justify-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                {actionBusy ? '正在提交取消…' : '取消分析'}
              </button>
            ) : null}

            {isPausedBudget ? (
              <div className="space-y-2.5">
                <label className="block text-xs font-medium text-ink">
                  新预算上限（元）
                  <input
                    type="number"
                    min={Math.max(1, Number(job.cost_spent.toFixed(2)))}
                    step="1"
                    value={newBudgetCap}
                    onChange={(e) => setNewBudgetCap(e.target.value)}
                    className="mt-1 h-9 w-full rounded-sm border border-line-strong bg-surface px-3 text-sm text-ink tabular-nums focus:border-accent focus:outline-none"
                  />
                </label>
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => {
                    const parsed = Number.parseFloat(newBudgetCap);
                    if (!Number.isFinite(parsed) || parsed <= job.cost_spent) {
                      setActionError('新预算上限必须高于当前已花费金额');
                      return;
                    }
                    void handleResume(parsed);
                  }}
                  className="inline-flex h-9 w-full items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  {actionBusy ? '正在恢复…' : '提高预算并继续'}
                </button>
              </div>
            ) : null}

            {isResumable ? (
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => void handleResume()}
                className="inline-flex h-9 w-full items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                {actionBusy ? '正在恢复…' : '从中断处继续'}
              </button>
            ) : null}

            {job.status === 'succeeded' ? (
              <div className="space-y-3">
                {clusterSummary && clusterSummary.l1_count > 0 ? (
                  <div className="rounded-sm border border-line bg-surface-sunken p-3.5 text-xs space-y-2">
                    <div className="font-medium text-ink">聚类与命名产出摘要</div>
                    <div className="grid grid-cols-3 gap-2 tabular-nums">
                      <div>
                        <div className="text-ink-muted">二级大类</div>
                        <div className="font-semi text-ink">{clusterSummary.l2_count} 类</div>
                      </div>
                      <div>
                        <div className="text-ink-muted">一级簇</div>
                        <div className="font-semi text-ink">{clusterSummary.l1_count} 个</div>
                      </div>
                      <div>
                        <div className="text-ink-muted">其他长尾</div>
                        <div className="font-semi text-ink">
                          {clusterSummary.other_bucket.children.length} 子簇
                        </div>
                      </div>
                    </div>
                    {clusterSummary.level2.length > 0 ? (
                      <div className="text-ink-muted">
                        覆盖大类：
                        {clusterSummary.level2
                          .slice(0, 5)
                          .map((g) => g.label)
                          .join('、')}
                        {clusterSummary.level2.length > 5 ? ' 等' : ''}
                      </div>
                    ) : null}
                  </div>
                ) : null}
                <p className="text-xs text-ink-muted">
                  已完成打标、向量化与分层命名（共 {doneCount} 条），可立即进入洞察看板下钻证据。
                </p>
                <Link
                  href={`/jobs/${jobId}/overview`}
                  className="inline-flex h-9 w-full items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors hover:bg-accent-hover"
                >
                  查看洞察看板 →
                </Link>
                <Link
                  href="/import"
                  className="inline-flex h-9 w-full items-center justify-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
                >
                  导入新一批对话
                </Link>
              </div>
            ) : null}
          </div>
        </div>
      </aside>
    </div>
  );
}
