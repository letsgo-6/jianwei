'use client';

import { ArrowRight, Download, FileCode2, RefreshCw } from 'lucide-react';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';

import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import {
  getEvalCasesExportUrl,
  listEvalSets,
  type EvalSetSummary,
} from '@/lib/api/evalcases';
import { formatDateTime } from '@/lib/format';

export default function EvalsEntryPage() {
  const [items, setItems] = useState<EvalSetSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listEvalSets();
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法加载评测集资产列表');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  return (
    <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
      <header className="flex min-h-[72px] flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-xl font-semi text-ink">评测集</h1>
          <p className="mt-1 text-sm text-ink-muted">
            从失败簇与机会卡片沉淀的可复测用例资产，支持键盘流审核及 promptfoo 导出
          </p>
        </div>
        <Link
          href="/import"
          className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
        >
          发起新分析任务
        </Link>
      </header>

      <div className="mt-8">
        {loading && items.length === 0 ? (
          <div className="space-y-3">
            <div className="h-24 animate-pulse rounded-sm border border-line bg-surface" />
            <div className="h-24 animate-pulse rounded-sm border border-line bg-surface" />
          </div>
        ) : error ? (
          <EmptyBlock
            title="评测集资产加载失败"
            description={error}
            action={
              <button
                type="button"
                onClick={() => void loadList()}
                className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                重新加载
              </button>
            }
          />
        ) : items.length === 0 ? (
          <EmptyBlock
            title="尚无已生成的回归评测集"
            description="完成日志分析任务（或进入任意已分析任务的簇详情 / 机会卡片）后，即可生成并在此审核导出。"
            action={
              <Link
                href="/"
                className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
              >
                返回工作台查看任务
              </Link>
            }
          />
        ) : (
          <div className="divide-y divide-line rounded-sm border border-line bg-surface">
            {items.map((item) => {
              const exportStatus = item.confirmed_count > 0 ? 'confirmed' : 'all';
              return (
                <div
                  key={item.job_id}
                  className="flex flex-wrap items-center justify-between gap-4 px-5 py-4"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <Link
                        href={`/jobs/${encodeURIComponent(item.job_id)}/evals`}
                        className="font-display text-base font-medium text-ink hover:text-accent hover:underline"
                      >
                        {item.job_name}
                      </Link>
                      <StatusBadge variant={item.confirmed_count > 0 ? 'success' : 'neutral'}>
                        已确认 {item.confirmed_count} / {item.total_primary}
                      </StatusBadge>
                      <StatusBadge variant="accent">
                        通过率 {(item.approval_rate * 100).toFixed(0)}%
                      </StatusBadge>
                    </div>
                    <p className="text-xs text-ink-muted tabular-nums">
                      数据集：{item.dataset_name} · 待审 {item.draft_count} · 已驳回{' '}
                      {item.rejected_count} · 簇内去重折叠 {item.dedup_folded_count} 条 ·{' '}
                      {formatDateTime(item.created_at)}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <a
                      href={getEvalCasesExportUrl(item.job_id, 'promptfoo', exportStatus)}
                      download
                      className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                    >
                      <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
                      promptfoo.yaml
                    </a>
                    <a
                      href={getEvalCasesExportUrl(item.job_id, 'jsonl', exportStatus)}
                      download
                      className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      导出 JSONL
                    </a>
                    <Link
                      href={`/jobs/${encodeURIComponent(item.job_id)}/evals`}
                      className="inline-flex h-8 items-center gap-1.5 rounded-sm bg-accent px-3.5 text-xs font-medium text-ink-inverse hover:bg-accent-hover"
                    >
                      进入审核台
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
