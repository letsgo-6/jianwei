'use client';

import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { ChevronDown, ChevronRight, RefreshCw } from 'lucide-react';
import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';

import { EmptyBlock } from '@/components/primitives/empty-block';
import { applyClusterOverride } from '@/lib/api/clusters';
import {
  failureRateBin,
  getJobMap,
  type JobMapResponse,
  type MapClusterCard,
} from '@/lib/api/insights';
import { useJobProgressContext } from '@/lib/hooks/use-job-progress';

function MapContent() {
  const params = useParams<{ jobId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const jobId = params?.jobId ?? '';
  const { job } = useJobProgressContext(jobId);
  const isDemo = Boolean(job?.is_demo || jobId === 'demo');
  const signalFilter = searchParams.get('signal');

  const [data, setData] = useState<JobMapResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeL2, setActiveL2] = useState<string>('ALL');
  const [otherExpanded, setOtherExpanded] = useState(false);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const loadMap = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await getJobMap(jobId, signalFilter);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '簇数据没能加载。');
    } finally {
      setLoading(false);
    }
  }, [jobId, signalFilter]);

  useEffect(() => {
    void loadMap();
  }, [loadMap]);

  const visibleCards: MapClusterCard[] = useMemo(() => {
    if (!data) return [];
    if (activeL2 === 'ALL') {
      return data.level2.flatMap((g) => g.children);
    }
    const group = data.level2.find((g) => g.id === activeL2);
    return group ? group.children : [];
  }, [activeL2, data]);

  const toggleSelect = (clusterId: string) => {
    setSelectedIds((prev) =>
      prev.includes(clusterId) ? prev.filter((id) => id !== clusterId) : [...prev, clusterId],
    );
  };

  const handleRenameSubmit = async (clusterId: string) => {
    const trimmed = renameDraft.trim();
    if (!trimmed) {
      setRenamingId(null);
      return;
    }
    setActionBusy(true);
    setActionMsg(null);
    try {
      await applyClusterOverride(jobId, {
        kind: 'rename',
        source_cluster_id: clusterId,
        payload: { name: trimmed },
      });
      setRenamingId(null);
      setActionMsg(`已重命名为「${trimmed}」，看板与统计同步更新。`);
      await loadMap();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : '重命名失败');
    } finally {
      setActionBusy(false);
    }
  };

  const handleMergeSelected = async () => {
    if (selectedIds.length < 2) return;
    const [targetId, ...sources] = selectedIds;
    setActionBusy(true);
    setActionMsg(null);
    try {
      for (const srcId of sources) {
        await applyClusterOverride(jobId, {
          kind: 'merge',
          source_cluster_id: srcId,
          target_cluster_id: targetId,
        });
      }
      setSelectedIds([]);
      setActionMsg(`已合并 ${sources.length + 1} 个簇并刷新占比与失败率。`);
      await loadMap();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : '合并操作失败');
    } finally {
      setActionBusy(false);
    }
  };

  const handleExclude = async (cluster: MapClusterCard) => {
    setActionBusy(true);
    setActionMsg(null);
    try {
      await applyClusterOverride(jobId, {
        kind: 'exclude',
        source_cluster_id: cluster.id,
      });
      setSelectedIds((prev) => prev.filter((id) => id !== cluster.id));
      setActionMsg(`已将「${cluster.label}」移出主地图视图。`);
      await loadMap();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : '排除失败');
    } finally {
      setActionBusy(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="space-y-6">
        <div className="h-12 w-80 rounded-sm bg-surface-sunken" />
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div key={idx} className="h-[268px] rounded-md border border-line bg-surface p-5 space-y-3">
              <div className="h-4 w-40 rounded-sm bg-surface-sunken" />
              <div className="h-3 w-56 rounded-sm bg-surface-sunken" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="max-w-reading-col rounded-md border border-danger bg-danger-wash p-6 text-sm text-danger">
        <h2 className="font-display text-lg font-semi">簇数据没能加载</h2>
        <p className="mt-1">{error ?? '未知错误'}</p>
        <button
          type="button"
          onClick={() => void loadMap()}
          className="mt-4 inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
          重试
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* 48px 页头 + 40px 确定性导语 */}
      <header className="space-y-2 border-b border-line pb-5">
        <div className="flex min-h-12 flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <h2 className="font-display text-xl font-semi text-ink">意图地图</h2>
            {signalFilter ? (
              <span className="inline-flex items-center gap-2 rounded-xs border border-line-strong bg-surface-sunken px-2.5 py-0.5 text-xs text-ink">
                信号筛选：{signalFilter}
                <button
                  type="button"
                  onClick={() => router.push(`/jobs/${encodeURIComponent(jobId)}/map`)}
                  className="text-accent hover:underline"
                >
                  清除
                </button>
              </span>
            ) : null}
          </div>

          {!isDemo ? (
            <div className="flex items-center gap-3">
              {selectedIds.length > 0 ? (
                <span className="text-xs text-ink-muted tabular-nums">
                  已选 {selectedIds.length} 簇（首个为合并目标）
                </span>
              ) : null}
              <button
                type="button"
                disabled={selectedIds.length < 2 || actionBusy}
                onClick={() => void handleMergeSelected()}
                className={`inline-flex h-9 items-center rounded-sm border px-4 text-sm font-medium transition-colors ${
                  selectedIds.length < 2 || actionBusy
                    ? 'border-line bg-surface-sunken text-ink-disabled'
                    : 'border-line-strong bg-surface text-ink hover:bg-surface-hover'
                }`}
              >
                合并选中
              </button>
            </div>
          ) : (
            <span className="text-xs text-ink-muted">示例报告 · 只读</span>
          )}
        </div>

        {/* 视觉焦点：确定性模板 20px 衬线导语 */}
        <p className="font-display text-lg text-ink tabular-nums">{data.headline}</p>
        {actionMsg ? <p className="text-xs text-accent">{actionMsg}</p> : null}
      </header>

      {/* 48px 横向大类 chip 栏 */}
      <div className="flex h-12 items-center gap-2 overflow-x-auto pb-1">
        <button
          type="button"
          onClick={() => setActiveL2('ALL')}
          className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-sm px-3 text-sm transition-colors ${
            activeL2 === 'ALL'
              ? 'bg-ink text-ink-inverse font-medium'
              : 'border border-line-strong bg-surface text-ink hover:bg-surface-hover'
          }`}
        >
          <span>全部大类</span>
          <span className="text-xs opacity-80 tabular-nums">{data.level2.length}</span>
        </button>

        {data.level2.map((group) => {
          const active = activeL2 === group.id;
          return (
            <button
              key={group.id}
              type="button"
              onClick={() => setActiveL2(group.id)}
              className={`inline-flex h-8 shrink-0 items-center gap-2 rounded-sm px-3 text-sm transition-colors ${
                active
                  ? 'bg-ink text-ink-inverse font-medium'
                  : 'border border-line-strong bg-surface text-ink hover:bg-surface-hover'
              }`}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ backgroundColor: active ? '#FAF9F6' : failureRateBin(group.failure_rate).color }}
                aria-hidden="true"
              />
              <span>{group.label}</span>
              <span className="text-xs opacity-80 tabular-nums">{group.size}</span>
            </button>
          );
        })}
      </div>

      {/* 簇卡片网格（1440 3列 / 1280 2列） */}
      {visibleCards.length === 0 ? (
        <EmptyBlock
          title={
            data.other_clusters.length > 0
              ? `当前视图仅剩长尾小簇（共 ${data.other_clusters.length} 个），已收进「其他」`
              : '没有符合筛选条件的意图簇'
          }
          description="可清除信号筛选条件或展开底部「其他」长尾桶继续下钻查看原始对话。"
          action={
            data.other_clusters.length > 0 ? (
              <button
                type="button"
                onClick={() => setOtherExpanded(true)}
                className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
              >
                展开其他长尾簇
              </button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
          {visibleCards.map((card) => {
            const selected = selectedIds.includes(card.id);
            const bin = failureRateBin(card.failure_rate);
            const failWidthPct = Math.min(100, Math.round(card.failure_rate * 100));
            return (
              <article
                key={card.id}
                className={`flex min-h-[268px] flex-col justify-between rounded-md border bg-surface p-5 transition-colors ${
                  selected ? 'border-accent bg-surface-selected' : 'border-line'
                }`}
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    {renamingId === card.id ? (
                      <input
                        type="text"
                        autoFocus
                        value={renameDraft}
                        onChange={(e) => setRenameDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') void handleRenameSubmit(card.id);
                          if (e.key === 'Escape') setRenamingId(null);
                        }}
                        onBlur={() => void handleRenameSubmit(card.id)}
                        className="h-8 w-full rounded-sm border border-accent bg-surface px-2 text-sm font-medium text-ink focus:outline-none"
                      />
                    ) : (
                      <Link
                        href={`/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(card.id)}`}
                        className="text-md font-medium text-ink hover:text-accent hover:underline"
                      >
                        {card.label}
                      </Link>
                    )}

                    {!isDemo ? (
                      <input
                        type="checkbox"
                        aria-label={`选择合并 ${card.label}`}
                        checked={selected}
                        onChange={() => toggleSelect(card.id)}
                        className="mt-1 h-4 w-4 shrink-0 cursor-pointer accent-accent"
                      />
                    ) : null}
                  </div>

                  {card.description ? (
                    <p className="line-clamp-2 text-xs text-ink-muted">{card.description}</p>
                  ) : null}

                  <div className="space-y-1.5 pt-1 text-xs tabular-nums">
                    <div className="flex items-center justify-between text-ink">
                      <span>
                        {card.size.toLocaleString('zh-CN')} 条 · {(card.share * 100).toFixed(1)}%
                      </span>
                      <span className="font-medium">
                        失败率 {(card.failure_rate * 100).toFixed(1)}%
                      </span>
                    </div>
                    {/* MiniBar 4px 顺序色阶 */}
                    <div className="h-1 w-full overflow-hidden rounded-xs bg-surface-sunken">
                      <div
                        className={`h-full ${bin.bgClass}`}
                        style={{ width: `${Math.max(4, failWidthPct)}%` }}
                      />
                    </div>
                  </div>

                  <ul className="space-y-1 border-t border-line pt-2.5 text-xs text-ink-muted">
                    {card.sample_summaries.slice(0, 3).map((summary, sIdx) => (
                      <li key={sIdx} className="truncate">
                        「{summary}」
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-line pt-3 text-xs">
                  {!isDemo ? (
                    <div className="flex items-center gap-3 text-ink-muted">
                      <button
                        type="button"
                        onClick={() => {
                          setRenamingId(card.id);
                          setRenameDraft(card.label);
                        }}
                        className="hover:text-ink hover:underline"
                      >
                        重命名
                      </button>
                      <button
                        type="button"
                        onClick={() => toggleSelect(card.id)}
                        className="hover:text-ink hover:underline"
                      >
                        {selected ? '取消选中' : '选中合并'}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleExclude(card)}
                        className="hover:text-danger hover:underline"
                      >
                        排除
                      </button>
                    </div>
                  ) : (
                    <span className="text-ink-muted">示例报告不支持此操作</span>
                  )}

                  <Link
                    href={`/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(card.id)}`}
                    className="font-medium text-accent hover:underline"
                  >
                    详情 →
                  </Link>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* 底部 44px 「其他」长尾簇可展开折叠行 */}
      {data.other_clusters.length > 0 ? (
        <section className="rounded-md border border-line bg-surface">
          <div className="flex h-11 items-center justify-between px-4">
            <button
              type="button"
              onClick={() => setOtherExpanded((prev) => !prev)}
              className="flex items-center gap-2 text-sm text-ink hover:text-accent"
            >
              {otherExpanded ? (
                <ChevronDown className="h-4 w-4 text-ink-muted" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-4 w-4 text-ink-muted" aria-hidden="true" />
              )}
              <span className="tabular-nums">
                其他 {data.other_clusters.length} 个长尾簇 · 占比{' '}
                {(data.other_share * 100).toFixed(1)}% · 共 {data.other_size.toLocaleString('zh-CN')} 条
              </span>
            </button>

            <div className="flex items-center gap-4 text-xs">
              <Link
                href={`/jobs/${encodeURIComponent(jobId)}/clusters/__other__`}
                className="text-accent hover:underline"
              >
                全部长尾会话 →
              </Link>
              <button
                type="button"
                onClick={() => setOtherExpanded((prev) => !prev)}
                className="text-ink-muted hover:text-ink"
              >
                {otherExpanded ? '收起' : '展开'}
              </button>
            </div>
          </div>

          {otherExpanded ? (
            <div className="grid grid-cols-1 gap-4 border-t border-line p-4 md:grid-cols-2 xl:grid-cols-3">
              {data.other_clusters.map((ch) => (
                <Link
                  key={ch.id}
                  href={`/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(ch.id)}`}
                  className="rounded-sm border border-line bg-surface-sunken p-4 transition-colors hover:border-line-strong hover:bg-surface-hover"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-sm font-medium text-ink">{ch.label}</span>
                    <span className="shrink-0 text-xs text-ink-muted tabular-nums">
                      {ch.size} 条 · {(ch.share * 100).toFixed(2)}%
                    </span>
                  </div>
                  <p className="mt-1 truncate text-xs text-ink-muted">
                    {ch.sample_summaries[0] ?? ch.description}
                  </p>
                </Link>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

export default function JobMapPage() {
  return (
    <Suspense
      fallback={<div className="h-64 rounded-sm bg-surface-sunken" />}
    >
      <MapContent />
    </Suspense>
  );
}
