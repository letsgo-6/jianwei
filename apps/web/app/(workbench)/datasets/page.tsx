'use client';

import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { StartAnalysisDrawer } from '@/components/domain/start-analysis-drawer';
import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import { listDatasets, type DatasetSummary } from '@/lib/api/datasets';
import { formatBytes, formatDateTime, formatNumber } from '@/lib/format';

export default function DatasetsPage() {
  const [items, setItems] = useState<DatasetSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerDatasetId, setDrawerDatasetId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listDatasets();
      setItems(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载数据集失败');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
      <header className="flex min-h-[72px] flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-xl font-semi text-ink">数据集</h1>
          <p className="mt-1 text-sm text-ink-muted tabular-nums">
            已导入 {formatNumber(items.length)} 份对话日志
          </p>
        </div>
        <Link
          href="/import"
          className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover"
        >
          导入日志
        </Link>
      </header>

      <div className="mt-6">
        {error ? (
          <div className="rounded-sm border border-danger bg-danger-wash px-4 py-3 text-sm text-danger">
            <span>{error}</span>
            <button type="button" onClick={() => void load()} className="ml-3 font-medium underline">
              重试
            </button>
          </div>
        ) : loading ? (
          <div className="space-y-2">
            <div className="h-14 rounded-sm bg-surface-sunken" />
            <div className="h-14 rounded-sm bg-surface-sunken" />
            <div className="h-14 rounded-sm bg-surface-sunken" />
          </div>
        ) : items.length === 0 ? (
          <EmptyBlock
            title="还没有导入的数据集"
            description="上传 JSON / JSONL / CSV 日志文件并完成字段映射，即可在此查看已入库的数据资产。"
            action={
              <Link
                href="/import"
                className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover"
              >
                导入日志
              </Link>
            }
          />
        ) : (
          <div className="overflow-x-auto rounded-sm border border-line bg-surface">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                  <th className="px-4 font-medium">数据集名称</th>
                  <th className="px-4 font-medium">格式</th>
                  <th className="px-4 font-medium">采样方式</th>
                  <th className="px-4 text-right font-medium">总记录</th>
                  <th className="px-4 text-right font-medium">跳过坏行</th>
                  <th className="px-4 text-right font-medium">大小</th>
                  <th className="px-4 text-right font-medium">创建时间</th>
                  <th className="px-4 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((ds) => {
                  const committedCount = ds.committed_conversations ?? ds.row_total;
                  const isCommitted = committedCount > 0;
                  return (
                    <tr
                      key={ds.id}
                      className="h-14 border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                    >
                      <td className="px-4">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-ink">{ds.name}</span>
                          {!isCommitted ? <StatusBadge variant="neutral">待入库草稿</StatusBadge> : null}
                        </div>
                        <div className="font-mono text-2xs text-ink-muted">{ds.id}</div>
                      </td>
                      <td className="px-4 font-mono text-xs uppercase text-ink-muted">
                        {ds.source_format}
                      </td>
                      <td className="px-4">
                        <StatusBadge variant="neutral">
                          {ds.sample_mode === 'random'
                            ? `随机 ${formatNumber(ds.sample_size ?? 0)} 条`
                            : '全量'}
                        </StatusBadge>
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
                            onClick={() => {
                              setDrawerDatasetId(ds.id);
                              setDrawerOpen(true);
                            }}
                            className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                          >
                            发起分析
                          </button>
                        ) : (
                          <Link
                            href="/import"
                            className="inline-flex h-8 items-center rounded-sm border border-line bg-surface-sunken px-3 text-xs font-medium text-ink-muted transition-colors duration-fast hover:border-line-strong hover:text-ink"
                          >
                            去入库
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <StartAnalysisDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        datasets={items}
        initialDatasetId={drawerDatasetId}
      />
    </div>
  );
}
