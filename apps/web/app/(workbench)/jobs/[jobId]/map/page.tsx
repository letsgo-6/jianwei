'use client';

import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { ChevronDown, ChevronRight, RefreshCw, RotateCcw, Undo2, X } from 'lucide-react';
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { EmptyBlock } from '@/components/primitives/empty-block';
import {
  applyClusterOverride,
  deleteClusterOverride,
  getEffectiveClusters,
  type ClusterNodeRead,
  type ClusterOverrideRead,
  type EffectiveClusterTreeResponse,
} from '@/lib/api/clusters';
import {
  failureRateBin,
  getJobMap,
  type JobMapResponse,
  type MapClusterCard,
} from '@/lib/api/insights';
import { formatDateTime } from '@/lib/format';
import { useJobProgressContext } from '@/lib/hooks/use-job-progress';

interface UndoToastState {
  message: string;
  overrideIds: string[];
}

function describeOverride(
  ov: ClusterOverrideRead,
  labelById: Map<string, string>,
): string {
  const srcName = ov.source_cluster_id
    ? (labelById.get(ov.source_cluster_id) ?? ov.source_cluster_id)
    : '';
  const dstName = ov.target_cluster_id
    ? (labelById.get(ov.target_cluster_id) ?? ov.target_cluster_id)
    : '';
  if (ov.kind === 'rename') {
    const nextName = String(ov.payload?.name ?? '').trim();
    return `重命名「${srcName || dstName}」→「${nextName || '新名称'}」`;
  }
  if (ov.kind === 'merge') {
    return `将「${srcName}」合并至「${dstName}」`;
  }
  if (ov.kind === 'exclude') {
    return `已排除簇「${srcName}」`;
  }
  if (ov.conversation_id) {
    return `移动会话 ${ov.conversation_id} 至「${dstName}」`;
  }
  return `调整簇「${srcName}」归属大类至「${dstName}」`;
}

function MapContent() {
  const params = useParams<{ jobId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const jobId = params?.jobId ?? '';
  const { job } = useJobProgressContext(jobId);
  const isDemo = Boolean(job?.is_demo || jobId === 'demo');
  const signalFilter = searchParams.get('signal');
  const urlCat = searchParams.get('cat');
  const urlShowOther = searchParams.get('show_other');

  const [data, setData] = useState<JobMapResponse | null>(null);
  const [fullTree, setFullTree] = useState<EffectiveClusterTreeResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeL2, setActiveL2] = useState<string>('ALL');
  const [otherExpanded, setOtherExpanded] = useState<boolean>(
    urlShowOther === '1' || urlShowOther === 'true',
  );
  const [historyOpen, setHistoryOpen] = useState(false);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [undoToast, setUndoToast] = useState<UndoToastState | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const pushToast = useCallback((message: string, overrideIds: string[]) => {
    setUndoToast({ message, overrideIds });
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setUndoToast(null);
      toastTimerRef.current = null;
    }, 6500);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    };
  }, []);

  const syncMapUrl = useCallback((patch: { cat?: string | null; show_other?: boolean | null }) => {
    if (typeof window === 'undefined') return;
    const sp = new URLSearchParams(window.location.search);
    if ('cat' in patch) {
      if (!patch.cat || patch.cat === 'ALL') sp.delete('cat');
      else sp.set('cat', patch.cat);
    }
    if ('show_other' in patch) {
      if (patch.show_other) sp.set('show_other', '1');
      else sp.delete('show_other');
    }
    const qs = sp.toString();
    const targetUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}`;
    if (targetUrl !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState(null, '', targetUrl);
    }
  }, []);

  const loadMap = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError(null);
    try {
      const [mapRes, treeRes] = await Promise.all([
        getJobMap(jobId, signalFilter),
        getEffectiveClusters(jobId, true),
      ]);
      setData(mapRes);
      setFullTree(treeRes);

      if (urlCat) {
        const matched = mapRes.level2.find((g) => g.id === urlCat || g.label === urlCat);
        setActiveL2(matched ? matched.id : 'ALL');
      } else {
        setActiveL2('ALL');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '簇数据没能加载。');
    } finally {
      setLoading(false);
    }
  }, [jobId, signalFilter, urlCat]);

  useEffect(() => {
    void loadMap();
  }, [loadMap]);

  useEffect(() => {
    setOtherExpanded(urlShowOther === '1' || urlShowOther === 'true');
  }, [urlShowOther]);

  const labelById = useMemo(() => {
    const map = new Map<string, string>();
    if (!fullTree) return map;
    for (const g of fullTree.level2) {
      map.set(g.id, g.label);
      for (const ch of g.children) {
        map.set(ch.id, ch.label);
      }
    }
    for (const ch of fullTree.other_bucket.children) {
      map.set(ch.id, ch.label);
    }
    return map;
  }, [fullTree]);

  const overrides = useMemo(() => fullTree?.overrides ?? [], [fullTree]);

  const excludedClusterEntries = useMemo(() => {
    if (!fullTree) return [] as Array<{ node: ClusterNodeRead; overrideId: string | null }>;
    const excludedSet = new Set(fullTree.excluded_cluster_ids);
    const excludeOverrideByCluster = new Map<string, string>();
    for (const ov of fullTree.overrides) {
      if (ov.kind === 'exclude' && ov.source_cluster_id) {
        excludeOverrideByCluster.set(ov.source_cluster_id, ov.id);
      }
    }
    const found: Array<{ node: ClusterNodeRead; overrideId: string | null }> = [];
    const seen = new Set<string>();
    for (const g of fullTree.level2) {
      if (excludedSet.has(g.id) && !seen.has(g.id)) {
        seen.add(g.id);
        found.push({ node: g, overrideId: excludeOverrideByCluster.get(g.id) ?? null });
      }
      for (const ch of g.children) {
        if ((ch.excluded || excludedSet.has(ch.id)) && !seen.has(ch.id)) {
          seen.add(ch.id);
          found.push({ node: ch, overrideId: excludeOverrideByCluster.get(ch.id) ?? null });
        }
      }
    }
    for (const ch of fullTree.other_bucket.children) {
      if ((ch.excluded || excludedSet.has(ch.id)) && !seen.has(ch.id)) {
        seen.add(ch.id);
        found.push({ node: ch, overrideId: excludeOverrideByCluster.get(ch.id) ?? null });
      }
    }
    return found;
  }, [fullTree]);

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

  const handleSelectL2 = (groupId: string, groupLabel?: string) => {
    setActiveL2(groupId);
    syncMapUrl({ cat: groupId === 'ALL' ? null : (groupLabel ?? groupId) });
  };

  const handleToggleOther = () => {
    setOtherExpanded((prev) => {
      const next = !prev;
      syncMapUrl({ show_other: next });
      return next;
    });
  };

  const handleRenameSubmit = async (clusterId: string) => {
    const trimmed = renameDraft.trim();
    if (!trimmed) {
      setRenamingId(null);
      return;
    }
    const prevIds = new Set(overrides.map((o) => o.id));
    setActionBusy(true);
    setActionError(null);
    try {
      const updated = await applyClusterOverride(jobId, {
        kind: 'rename',
        source_cluster_id: clusterId,
        payload: { name: trimmed },
      });
      const addedIds = updated.overrides.filter((o) => !prevIds.has(o.id)).map((o) => o.id);
      setRenamingId(null);
      await loadMap();
      pushToast(`已重命名为「${trimmed}」`, addedIds);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '重命名失败');
    } finally {
      setActionBusy(false);
    }
  };

  const handleMergeSelected = async () => {
    if (selectedIds.length < 2) return;
    const [targetId, ...sources] = selectedIds;
    const prevIds = new Set(overrides.map((o) => o.id));
    setActionBusy(true);
    setActionError(null);
    try {
      let latestOverrides: ClusterOverrideRead[] = [];
      for (const srcId of sources) {
        const updated = await applyClusterOverride(jobId, {
          kind: 'merge',
          source_cluster_id: srcId,
          target_cluster_id: targetId,
        });
        latestOverrides = updated.overrides;
      }
      const addedIds = latestOverrides.filter((o) => !prevIds.has(o.id)).map((o) => o.id);
      setSelectedIds([]);
      await loadMap();
      pushToast(`已合并 ${sources.length + 1} 个簇并刷新统计`, addedIds);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '合并操作失败');
    } finally {
      setActionBusy(false);
    }
  };

  const handleExclude = async (cluster: MapClusterCard) => {
    const prevIds = new Set(overrides.map((o) => o.id));
    setActionBusy(true);
    setActionError(null);
    try {
      const updated = await applyClusterOverride(jobId, {
        kind: 'exclude',
        source_cluster_id: cluster.id,
      });
      const addedIds = updated.overrides.filter((o) => !prevIds.has(o.id)).map((o) => o.id);
      setSelectedIds((prev) => prev.filter((id) => id !== cluster.id));
      await loadMap();
      pushToast(`已将「${cluster.label}」移出主地图`, addedIds);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '排除失败');
    } finally {
      setActionBusy(false);
    }
  };

  const handleRevokeOverrides = async (overrideIds: string[], toastLabel?: string) => {
    if (overrideIds.length === 0) return;
    setActionBusy(true);
    setActionError(null);
    try {
      for (const oid of [...overrideIds].reverse()) {
        await deleteClusterOverride(jobId, oid);
      }
      setUndoToast(null);
      await loadMap();
      if (toastLabel) {
        pushToast(toastLabel, []);
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '撤销干预记录失败');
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
            <div
              key={idx}
              className="h-[268px] space-y-3 rounded-md border border-line bg-surface p-5"
            >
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
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => setHistoryOpen((prev) => !prev)}
                className={`inline-flex h-9 items-center gap-1.5 rounded-sm border px-3.5 text-xs font-medium transition-colors tabular-nums ${
                  historyOpen || overrides.length > 0
                    ? 'border-line-strong bg-surface text-ink hover:bg-surface-hover'
                    : 'border-line bg-surface text-ink-muted hover:text-ink'
                }`}
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  已调整记录 / 已排除簇（{overrides.length}）
                </span>
              </button>

              {selectedIds.length > 0 ? (
                <span className="text-xs text-ink-muted tabular-nums">
                  已选 {selectedIds.length} 簇（首个为合并目标）
                </span>
              ) : null}
              <button
                type="button"
                disabled={selectedIds.length < 2 || actionBusy}
                aria-disabled={selectedIds.length < 2 || actionBusy}
                onClick={() => void handleMergeSelected()}
                className={`inline-flex h-9 items-center rounded-sm border px-4 text-sm font-medium transition-colors ${
                  selectedIds.length < 2 || actionBusy
                    ? 'cursor-not-allowed border-line bg-surface-sunken text-ink-disabled'
                    : 'border-line-strong bg-surface text-ink hover:bg-surface-hover'
                }`}
              >
                合并选中
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-3">
              {overrides.length > 0 ? (
                <button
                  type="button"
                  onClick={() => setHistoryOpen((prev) => !prev)}
                  className="text-xs text-ink-muted hover:text-ink hover:underline tabular-nums"
                >
                  已调整记录（{overrides.length}）
                </button>
              ) : null}
              <span className="text-xs text-ink-muted">示例报告 · 只读</span>
            </div>
          )}
        </div>

        {/* 视觉焦点：确定性模板 20px 衬线导语 */}
        <p className="font-display text-lg text-ink tabular-nums">{data.headline}</p>
        {actionError ? <p className="text-xs text-danger">{actionError}</p> : null}
      </header>

      {/* 可展开叠加层恢复抽屉 */}
      {historyOpen ? (
        <section
          aria-label="叠加层调整记录与恢复抽屉"
          className="space-y-4 rounded-md border border-line-strong bg-surface p-5 shadow-popover"
        >
          <div className="flex items-center justify-between border-b border-line pb-3">
            <div>
              <h3 className="text-sm font-semi text-ink">
                叠加层调整记录与已排除簇（非破坏性，可随时撤销恢复）
              </h3>
              <p className="mt-0.5 text-xs text-ink-muted">
                撤销后系统将立即重算并刷新看板与机会排序。
              </p>
            </div>
            <button
              type="button"
              onClick={() => setHistoryOpen(false)}
              aria-label="关闭恢复抽屉"
              className="inline-flex h-7 w-7 items-center justify-center rounded-sm text-ink-muted hover:bg-surface-hover hover:text-ink"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          {excludedClusterEntries.length > 0 ? (
            <div className="space-y-2">
              <div className="text-xs font-medium text-ink">
                已排除簇（{excludedClusterEntries.length}）
              </div>
              <ul className="divide-y divide-line rounded-sm border border-line bg-surface-sunken">
                {excludedClusterEntries.map(({ node, overrideId }) => (
                  <li
                    key={node.id}
                    className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-medium text-ink">{node.label}</span>
                      <span className="ml-2 text-ink-muted tabular-nums">
                        {node.size} 条 · 失败率 {(node.failure_rate * 100).toFixed(1)}%
                      </span>
                    </div>
                    {!isDemo && overrideId ? (
                      <button
                        type="button"
                        disabled={actionBusy}
                        aria-disabled={actionBusy}
                        onClick={() =>
                          void handleRevokeOverrides(
                            [overrideId],
                            `已恢复「${node.label}」至主地图`,
                          )
                        }
                        className="inline-flex h-7 items-center gap-1 rounded-sm border border-line-strong bg-surface px-2.5 font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                      >
                        <Undo2 className="h-3 w-3" aria-hidden="true" />
                        恢复
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          <div className="space-y-2">
            <div className="text-xs font-medium text-ink">
              全部叠加记录（{overrides.length}）
            </div>
            {overrides.length === 0 ? (
              <p className="rounded-sm border border-line bg-surface-sunken px-3.5 py-4 text-xs text-ink-muted">
                当前还没有人工重命名、合并或排除记录。
              </p>
            ) : (
              <ul className="divide-y divide-line rounded-sm border border-line bg-surface">
                {[...overrides].reverse().map((ov) => (
                  <li
                    key={ov.id}
                    className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-medium text-ink">
                        {describeOverride(ov, labelById)}
                      </span>
                      <span className="ml-2 font-mono text-2xs text-ink-muted tabular-nums">
                        {formatDateTime(ov.created_at)}
                      </span>
                    </div>
                    {!isDemo ? (
                      <button
                        type="button"
                        disabled={actionBusy}
                        aria-disabled={actionBusy}
                        onClick={() =>
                          void handleRevokeOverrides([ov.id], '已撤销一条叠加干预记录')
                        }
                        className="inline-flex h-7 items-center gap-1 rounded-sm border border-line-strong bg-surface px-2.5 font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                      >
                        <Undo2 className="h-3 w-3" aria-hidden="true" />
                        撤销
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      ) : null}

      {/* 48px 横向大类 chip 栏 */}
      <div className="flex h-12 items-center gap-2 overflow-x-auto pb-1">
        <button
          type="button"
          onClick={() => handleSelectL2('ALL')}
          className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-sm px-3 text-sm transition-colors ${
            activeL2 === 'ALL'
              ? 'bg-ink font-medium text-ink-inverse'
              : 'border border-line-strong bg-surface text-ink hover:bg-surface-hover'
          }`}
        >
          <span>全部大类</span>
          <span className="text-xs tabular-nums">{data.level2.length}</span>
        </button>

        {data.level2.map((group) => {
          const active = activeL2 === group.id;
          return (
            <button
              key={group.id}
              type="button"
              onClick={() => handleSelectL2(group.id, group.label)}
              className={`inline-flex h-8 shrink-0 items-center gap-2 rounded-sm px-3 text-sm transition-colors ${
                active
                  ? 'bg-ink font-medium text-ink-inverse'
                  : 'border border-line-strong bg-surface text-ink hover:bg-surface-hover'
              }`}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{
                  backgroundColor: active ? '#FAF9F6' : failureRateBin(group.failure_rate).color,
                }}
                aria-hidden="true"
              />
              <span>{group.label}</span>
              <span className="text-xs tabular-nums">{group.size}</span>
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
                onClick={() => {
                  setOtherExpanded(true);
                  syncMapUrl({ show_other: true });
                }}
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
          <div className="flex h-row-compact items-center justify-between px-4">
            <button
              type="button"
              onClick={handleToggleOther}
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
                onClick={handleToggleOther}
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

      {/* 右下角撤销 Toast（04 §5.13） */}
      {undoToast ? (
        <div
          role="status"
          className="fixed bottom-6 right-6 z-toast flex w-[360px] max-w-[calc(100vw-32px)] items-center justify-between gap-3 rounded-sm bg-ink px-4 py-3 text-sm text-ink-inverse shadow-popover"
        >
          <span className="min-w-0 truncate">{undoToast.message}</span>
          {undoToast.overrideIds.length > 0 && !isDemo ? (
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => void handleRevokeOverrides(undoToast.overrideIds)}
              className="shrink-0 font-medium text-ink-inverse underline hover:text-surface-selected"
            >
              撤销
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default function JobMapPage() {
  return (
    <Suspense fallback={<div className="h-64 rounded-sm bg-surface-sunken" />}>
      <MapContent />
    </Suspense>
  );
}
