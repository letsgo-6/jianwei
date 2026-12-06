'use client';

import Link from 'next/link';
import { useParams, usePathname } from 'next/navigation';
import { ArrowLeft } from 'lucide-react';
import type { ReactNode } from 'react';

import { getJobStatusBadge } from '@/components/domain/job-strip';
import { StatusBadge } from '@/components/primitives/status-badge';
import { JobProgressProvider, useJobProgressContext } from '@/lib/hooks/use-job-progress';

function JobChrome({ jobId, children }: { jobId: string; children: ReactNode }) {
  const pathname = usePathname();
  const { job } = useJobProgressContext(jobId);
  const badge = job ? getJobStatusBadge(job.status) : null;
  const isMonitor = pathname === `/jobs/${jobId}` || pathname === `/jobs/${jobId}/`;
  const isOverview = pathname.startsWith(`/jobs/${jobId}/overview`);
  const isMap =
    pathname.startsWith(`/jobs/${jobId}/map`) || pathname.startsWith(`/jobs/${jobId}/clusters`);
  const isOpportunities = pathname.startsWith(`/jobs/${jobId}/opportunities`);
  const isEvals = pathname.startsWith(`/jobs/${jobId}/evals`);

  return (
    <div className="min-h-full">
      {/* 56px CONTEXTBAR + 44px TABBAR（04 §4.3） */}
      <header className="sticky top-0 z-10 border-b border-line bg-paper">
        <div className="mx-auto flex h-contextbar-h max-w-content-max items-center justify-between gap-4 px-8">
          <div className="flex min-w-0 items-center gap-4">
            <Link
              href="/"
              className="inline-flex shrink-0 items-center gap-1.5 text-sm text-ink-muted transition-colors hover:text-ink"
            >
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              返回工作台
            </Link>
            <span className="h-4 w-px bg-line" aria-hidden="true" />
            <h1 className="truncate font-display text-lg font-semi text-ink">
              {job ? job.name : `任务 ${jobId}`}
            </h1>
            {badge ? (
              <StatusBadge variant={badge.variant} dot={job?.status === 'running'}>
                {badge.label}
              </StatusBadge>
            ) : null}
          </div>

          {job ? (
            <div className="flex shrink-0 items-center gap-3">
              {job.is_demo ? <StatusBadge variant="neutral">示例 · 只读</StatusBadge> : null}
              <div className="hidden text-xs text-ink-muted tabular-nums md:block">
                数据集：{job.dataset_name}
              </div>
            </div>
          ) : null}
        </div>

        <nav
          aria-label="任务视图切换"
          className="mx-auto flex h-tabbar-h max-w-content-max items-center gap-6 border-t border-line px-8"
        >
          <Link
            href={`/jobs/${jobId}/overview`}
            className={`inline-flex h-full items-center border-b-2 text-sm font-medium ${
              isOverview
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            概览
          </Link>

          <Link
            href={`/jobs/${jobId}/map`}
            className={`inline-flex h-full items-center border-b-2 text-sm font-medium ${
              isMap
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            意图地图
          </Link>

          <Link
            href={`/jobs/${jobId}/opportunities`}
            className={`inline-flex h-full items-center border-b-2 text-sm font-medium ${
              isOpportunities
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            机会
          </Link>

          <Link
            href={`/jobs/${jobId}/evals`}
            className={`inline-flex h-full items-center border-b-2 text-sm font-medium ${
              isEvals
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            评测集
          </Link>

          <Link
            href={`/jobs/${jobId}`}
            className={`inline-flex h-full items-center border-b-2 text-sm font-medium ${
              isMonitor
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            运行监控
          </Link>
        </nav>
      </header>

      <div className="mx-auto max-w-content-max px-8 py-8">{children}</div>
    </div>
  );
}

export default function JobDetailLayout({ children }: { children: ReactNode }) {
  const params = useParams<{ jobId: string }>();
  const jobId = params?.jobId ?? '';

  return (
    <JobProgressProvider jobId={jobId}>
      <JobChrome jobId={jobId}>{children}</JobChrome>
    </JobProgressProvider>
  );
}
