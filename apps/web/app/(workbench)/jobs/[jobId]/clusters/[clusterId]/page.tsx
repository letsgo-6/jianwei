'use client';

import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { Pencil, RefreshCw, Search } from 'lucide-react';
import { Suspense, useCallback, useEffect, useRef, useState } from 'react';

import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import {
  applyClusterOverride,
  getClusterDetail,
  getEffectiveClusters,
  type ClusterDetailResponse,
  type ClusterNodeRead,
} from '@/lib/api/clusters';
import {
  FAILURE_TYPE_LABELS,
  failureRateBin,
  listClusterConversations,
  type ClusterConversationItem,
} from '@/lib/api/insights';
import { generateJobEvalCases } from '@/lib/api/evalcases';
import { useJobProgressContext } from '@/lib/hooks/use-job-progress';

const FAILURE_CODES = ['F-HAL', 'F-OFF', 'F-INT', 'F-KNO', 'F-TOOL', 'F-REF'] as const;

function outcomeVariant(outcome: string) {
  if (outcome === '成功') return 'success' as const;
  if (outcome === '失败') return 'danger' as const;
  if (outcome === '部分成功') return 'warn' as const;
  return 'neutral' as const;
}

function ClusterDetailContent() {
  const params = useParams<{ jobId: string; clusterId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const jobId = params?.jobId ?? '';
  const clusterId = params?.clusterId ?? '';
  const { job } = useJobProgressContext(jobId);
  const isDemo = Boolean(job?.is_demo);

  const urlOutcome = searchParams.get('outcome') ?? '';
  const urlFailureType = searchParams.get('failure_type') ?? '';
  const urlSignal = searchParams.get('signal') ?? '';
  const urlHasSignal = searchParams.get('has_signal') === 'true';
  const urlQ = searchParams.get('q') ?? '';
  const urlPage = Math.max(1, Number.parseInt(searchParams.get('page') ?? '1', 10) || 1);

  const [detail, setDetail] = useState<ClusterDetailResponse | null>(null);
  const [peerClusters, setPeerClusters] = useState<ClusterNodeRead[]>([]);
  const [convs, setConvs] = useState<ClusterConversationItem[]>([]);
  const [convTotal, setConvTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [convLoading, setConvLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRestoredRef = useRef(false);

  const [editingField, setEditingField] = useState<'name' | 'desc' | null>(null);
  const [nameDraft, setNameDraft] = useState('');
  const [descDraft, setDescDraft] = useState('');
  const [mergeTargetId, setMergeTargetId] = useState('');
  const [overrideBusy, setOverrideBusy] = useState(false);
  const [overrideMsg, setOverrideMsg] = useState<string | null>(null);
  const [searchDraft, setSearchDraft] = useState(urlQ);

  const updateFilterUrl = useCallback(
    (patch: Record<string, string | null>) => {
      const sp = new URLSearchParams(searchParams.toString());
      for (const [k, v] of Object.entries(patch)) {
        if (!v) sp.delete(k);
        else sp.set(k, v);
      }
      if (!('page' in patch)) {
        sp.delete('page');
      }
      const qs = sp.toString();
      router.replace(
        `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(clusterId)}${qs ? `?${qs}` : ''}`,
      );
    },
    [clusterId, jobId, router, searchParams],
  );

  const loadDetailAndPeers = useCallback(async () => {
    if (!jobId || !clusterId) return;
    setLoading(true);
    setError(null);
    try {
      const [det, tree] = await Promise.all([
        getClusterDetail(jobId, clusterId),
        getEffectiveClusters(jobId),
      ]);
      setDetail(det);
      setNameDraft(det.cluster.label);
      setDescDraft(det.cluster.description);

      const allPeers =
        det.cluster.level === 2
          ? tree.level2.filter((g) => g.id !== clusterId)
          : tree.level2.flatMap((g) => g.children).filter((c) => c.id !== clusterId);
      setPeerClusters(allPeers);
      if (allPeers.length > 0 && !mergeTargetId) {
        setMergeTargetId(allPeers[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '这簇的数据没能加载。');
    } finally {
      setLoading(false);
    }
  }, [clusterId, jobId, mergeTargetId]);

  const loadConversations = useCallback(async () => {
    if (!jobId || !clusterId) return;
    setConvLoading(true);
    try {
      const res = await listClusterConversations(jobId, clusterId, {
        page: urlPage,
        size: 50,
        outcome: urlOutcome || undefined,
        failure_type: urlFailureType || undefined,
        signal: urlSignal || undefined,
        has_signal: urlHasSignal,
        q: urlQ || undefined,
      });
      setConvs(res.items);
      setConvTotal(res.total);
    } catch {
      setConvs([]);
      setConvTotal(0);
    } finally {
      setConvLoading(false);
    }
  }, [clusterId, jobId, urlFailureType, urlHasSignal, urlOutcome, urlPage, urlQ, urlSignal]);

  useEffect(() => {
    void loadDetailAndPeers();
  }, [loadDetailAndPeers]);

  useEffect(() => {
    void loadConversations();
  }, [loadConversations]);

  useEffect(() => {
    setSearchDraft(urlQ);
  }, [urlQ]);

  // 从会话详情返回时恢复原滚动位置（04 §7.3）
  useEffect(() => {
    if (loading || convLoading || scrollRestoredRef.current || typeof window === 'undefined') {
      return;
    }
    const key = `jw:cluster-return:${jobId}:${clusterId}`;
    const raw = window.sessionStorage.getItem(key);
    if (!raw) {
      scrollRestoredRef.current = true;
      return;
    }
    try {
      const parsed = JSON.parse(raw) as { href?: string; scrollY?: number };
      const curHref = `${window.location.pathname}${window.location.search}`;
      if (parsed.href === curHref && typeof parsed.scrollY === 'number' && parsed.scrollY > 0) {
        scrollRestoredRef.current = true;
        window.requestAnimationFrame(() => {
          window.scrollTo({ top: parsed.scrollY ?? 0, behavior: 'instant' as ScrollBehavior });
        });
        window.sessionStorage.setItem(key, JSON.stringify({ href: parsed.href, scrollY: 0 }));
      }
    } catch {
      scrollRestoredRef.current = true;
    }
  }, [clusterId, convLoading, jobId, loading]);

  const saveClusterReturnContext = useCallback(() => {
    if (typeof window === 'undefined') return;
    const key = `jw:cluster-return:${jobId}:${clusterId}`;
    window.sessionStorage.setItem(
      key,
      JSON.stringify({
        href: `${window.location.pathname}${window.location.search}`,
        scrollY: window.scrollY,
      }),
    );
  }, [clusterId, jobId]);

  const saveInlineEdit = async () => {
    if (!detail || !editingField) return;
    const nextName = nameDraft.trim() || detail.cluster.label;
    const nextDesc = descDraft.trim();
    if (nextName === detail.cluster.label && nextDesc === detail.cluster.description) {
      setEditingField(null);
      return;
    }
    setOverrideBusy(true);
    try {
      await applyClusterOverride(jobId, {
        kind: 'rename',
        source_cluster_id: clusterId,
        payload: { name: nextName, description: nextDesc },
      });
      setEditingField(null);
      setOverrideMsg('已保存并同步刷新看板与机会口径。');
      await loadDetailAndPeers();
    } catch (err) {
      setOverrideMsg(err instanceof Error ? err.message : '保存失败');
    } finally {
      setOverrideBusy(false);
    }
  };

  const handleMergeInto = async () => {
    if (!mergeTargetId) return;
    setOverrideBusy(true);
    try {
      await applyClusterOverride(jobId, {
        kind: 'merge',
        source_cluster_id: clusterId,
        target_cluster_id: mergeTargetId,
      });
      router.push(
        `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(mergeTargetId)}`,
      );
    } catch (err) {
      setOverrideMsg(err instanceof Error ? err.message : '合并失败');
      setOverrideBusy(false);
    }
  };

  const handleExcludeCluster = async () => {
    setOverrideBusy(true);
    try {
      await applyClusterOverride(jobId, {
        kind: 'exclude',
        source_cluster_id: clusterId,
      });
      router.push(`/jobs/${encodeURIComponent(jobId)}/map`);
    } catch (err) {
      setOverrideMsg(err instanceof Error ? err.message : '排除失败');
      setOverrideBusy(false);
    }
  };

  const handleGenerateEvalCases = async () => {
    setOverrideBusy(true);
    setOverrideMsg(null);
    try {
      const res = await generateJobEvalCases(jobId, {
        cluster_ids: clusterId === '__other__' ? undefined : [clusterId],
        max_cases: 50,
      });
      setOverrideMsg(
        `已生成 ${res.created_count} 条主用例（折叠 ${res.dedup_folded_count} 条），正在跳转评测工作台…`,
      );
      router.push(`/jobs/${encodeURIComponent(jobId)}/evals`);
    } catch (err) {
      setOverrideMsg(err instanceof Error ? err.message : '生成评测用例失败');
      setOverrideBusy(false);
    }
  };

  if (loading && !detail) {
    return (
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,720px)_320px]">
        <div className="space-y-4">
          <div className="h-8 w-64 rounded-sm bg-surface-sunken" />
          <div className="h-16 rounded-sm bg-surface-sunken" />
          <div className="h-64 rounded-sm bg-surface-sunken" />
        </div>
        <div className="h-64 rounded-md border border-line bg-surface p-5" />
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="max-w-reading-col rounded-md border border-danger bg-danger-wash p-6 text-sm text-danger">
        <h2 className="font-display text-lg font-semi">这簇的数据没能加载</h2>
        <p className="mt-1">{error ?? '未知错误，可能是刚刚被合并或移出。'}</p>
        <div className="mt-4 flex items-center gap-3">
          <button
            type="button"
            onClick={() => void loadDetailAndPeers()}
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            重试
          </button>
          <Link href={`/jobs/${jobId}/map`} className="text-xs font-medium text-ink underline">
            返回意图地图
          </Link>
        </div>
      </div>
    );
  }

  const { cluster, parent_label, samples, children_clusters } = detail;
  const maxFailCount = Math.max(
    1,
    ...FAILURE_CODES.map((c) => Number(cluster.failure_breakdown[c] ?? 0)),
  );
  const totalPages = Math.max(1, Math.ceil(convTotal / 50));
  const convHref = (cid: string) =>
    `/conversations/${encodeURIComponent(cid)}?job_id=${encodeURIComponent(jobId)}&cluster_id=${encodeURIComponent(clusterId)}`;

  return (
    <div className="grid grid-cols-1 items-start gap-8 lg:grid-cols-[minmax(0,720px)_320px]">
      {/* 主列 720px */}
      <div className="space-y-8">
        {/* 原地可编辑簇名与描述 */}
        <header className="space-y-2 border-b border-line pb-5">
          {!isDemo && clusterId !== '__other__' && editingField === 'name' ? (
            <input
              type="text"
              autoFocus
              value={nameDraft}
              onChange={(e) => setNameDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void saveInlineEdit();
                if (e.key === 'Escape') {
                  setNameDraft(cluster.label);
                  setEditingField(null);
                }
              }}
              onBlur={() => void saveInlineEdit()}
              className="h-10 w-full rounded-sm border-b-2 border-line-strong bg-surface px-2 font-display text-xl font-semi text-ink focus:border-accent focus:outline-none"
            />
          ) : (
            <div className="group flex items-center gap-2">
              <h2 className="font-display text-xl font-semi text-ink">{cluster.label}</h2>
              {!isDemo && clusterId !== '__other__' ? (
                <button
                  type="button"
                  title="编辑簇名称"
                  onClick={() => setEditingField('name')}
                  className="text-ink-muted opacity-0 transition-opacity group-hover:opacity-100 hover:text-ink"
                >
                  <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : null}
            </div>
          )}

          {!isDemo && clusterId !== '__other__' && editingField === 'desc' ? (
            <input
              type="text"
              autoFocus
              value={descDraft}
              onChange={(e) => setDescDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void saveInlineEdit();
                if (e.key === 'Escape') {
                  setDescDraft(cluster.description);
                  setEditingField(null);
                }
              }}
              onBlur={() => void saveInlineEdit()}
              className="h-8 w-full rounded-sm border-b border-line-strong bg-surface px-2 text-sm text-ink focus:border-accent focus:outline-none"
            />
          ) : (
            <div className="group flex items-center gap-2">
              <p className="text-sm text-ink-muted">
                {cluster.description || '点击添加簇说明'}
              </p>
              {!isDemo && clusterId !== '__other__' ? (
                <button
                  type="button"
                  title="编辑簇描述"
                  onClick={() => setEditingField('desc')}
                  className="text-ink-muted opacity-0 transition-opacity group-hover:opacity-100 hover:text-ink"
                >
                  <Pencil className="h-3 w-3" aria-hidden="true" />
                </button>
              ) : null}
            </div>
          )}
          {overrideMsg ? <p className="text-xs text-accent">{overrideMsg}</p> : null}
        </header>

        {/* 视觉焦点：三个数字行（620 / 26.1% / 41.2%） */}
        <section className="grid grid-cols-3 divide-x divide-line border-b border-line pb-6">
          <div className="pr-6">
            <div className="font-display text-2xl font-semi text-ink tabular-nums">
              {cluster.size.toLocaleString('zh-CN')}
            </div>
            <div className="mt-1 text-xs text-ink-muted">会话数</div>
          </div>
          <div className="px-6">
            <div className="font-display text-2xl font-semi text-ink tabular-nums">
              {(cluster.share * 100).toFixed(1)}%
            </div>
            <div className="mt-1 text-xs text-ink-muted">占全站有效会话</div>
          </div>
          <div className="pl-6">
            <div className="font-display text-2xl font-semi text-ink tabular-nums">
              {(cluster.failure_rate * 100).toFixed(1)}%
            </div>
            <div className="mt-1 text-xs text-ink-muted">失败率（含部分成功×0.5）</div>
          </div>
        </section>

        {/* 若为二级大类或「其他」桶，先列出底层子簇可继续下钻 */}
        {children_clusters.length > 0 ? (
          <section className="space-y-3 border-b border-line pb-6">
            <h3 className="text-base font-medium text-ink">
              包含细分簇（{children_clusters.length} 个）
            </h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {children_clusters.map((ch) => (
                <Link
                  key={ch.id}
                  href={`/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(ch.id)}`}
                  className="flex items-center justify-between rounded-sm border border-line bg-surface px-4 py-3 text-sm hover:border-line-strong hover:bg-surface-hover"
                >
                  <span className="truncate font-medium text-ink">{ch.label}</span>
                  <span className="shrink-0 text-xs text-ink-muted tabular-nums">
                    {ch.size} 条 · 失败 {(ch.failure_rate * 100).toFixed(1)}%
                  </span>
                </Link>
              ))}
            </div>
          </section>
        ) : null}

        {/* TypeBars：6 类失败类型分布（点击联动下方会话筛选） */}
        <section className="space-y-3 border-b border-line pb-6">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-medium text-ink">失败类型分布</h3>
            {urlFailureType ? (
              <button
                type="button"
                onClick={() => updateFilterUrl({ failure_type: null })}
                className="text-xs text-accent hover:underline"
              >
                清除类型筛选（{FAILURE_TYPE_LABELS[urlFailureType] ?? urlFailureType}）
              </button>
            ) : null}
          </div>

          <div className="space-y-2">
            {FAILURE_CODES.map((code) => {
              const cnt = Number(cluster.failure_breakdown[code] ?? 0);
              const barPct = cnt > 0 ? Math.max(4, Math.round((cnt / maxFailCount) * 100)) : 0;
              const ratioInCluster = cluster.size > 0 ? cnt / cluster.size : 0;
              const bin = failureRateBin(ratioInCluster);
              const selected = urlFailureType === code;

              return (
                <button
                  key={code}
                  type="button"
                  onClick={() =>
                    updateFilterUrl({
                      failure_type: selected ? null : code,
                      outcome: selected ? urlOutcome || null : '失败',
                    })
                  }
                  className={`flex h-9 w-full items-center gap-3 rounded-sm px-2 text-left text-sm transition-colors hover:bg-surface-hover ${
                    selected ? 'bg-surface-selected font-medium' : ''
                  }`}
                >
                  <span className="w-32 shrink-0 truncate text-ink">
                    {FAILURE_TYPE_LABELS[code] ?? code}
                  </span>
                  <div className="h-1 flex-1 overflow-hidden rounded-xs bg-surface-sunken">
                    <div
                      className={`h-full ${bin.bgClass}`}
                      style={{ width: `${barPct}%` }}
                    />
                  </div>
                  <span className="w-14 shrink-0 text-right text-xs text-ink-muted tabular-nums">
                    {cnt.toLocaleString('zh-CN')}
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        {/* 代表会话（整块可点直达 /conversations/[id]） */}
        {samples.length > 0 ? (
          <section className="space-y-3 border-b border-line pb-6">
            <h3 className="text-base font-medium text-ink">代表会话（{samples.length} 条）</h3>
            <div className="space-y-3">
              {samples.map((item) => (
                <Link
                  key={item.conversation_id}
                  href={convHref(item.conversation_id)}
                  onClick={saveClusterReturnContext}
                  className="block rounded-md border border-line bg-surface p-4 transition-colors hover:border-line-strong hover:bg-surface-hover"
                >
                  <div className="font-display text-base text-ink">「{item.task_summary}」</div>
                  {item.evidence ? (
                    <p className="mt-1.5 truncate text-xs text-ink-muted">
                      关键证据：{item.evidence}
                    </p>
                  ) : null}
                  <div className="mt-2.5 flex flex-wrap items-center gap-2 text-xs">
                    <StatusBadge variant={outcomeVariant(item.outcome)}>{item.outcome}</StatusBadge>
                    {item.failure_types.map((ft) => (
                      <span key={ft} className="text-ink-muted">
                        {FAILURE_TYPE_LABELS[ft] ?? ft}
                      </span>
                    ))}
                    <span className="ml-auto text-accent">查看原文 →</span>
                  </div>
                </Link>
              ))}
            </div>
          </section>
        ) : null}

        {/* 全部会话筛选表（两次点击到原文 + URL 筛选持久化） */}
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-base font-medium text-ink tabular-nums">
              全部会话（{convTotal.toLocaleString('zh-CN')} 条）
            </h3>
          </div>

          {/* 48px FilterBar */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() =>
                updateFilterUrl({ outcome: urlOutcome === '失败' ? null : '失败' })
              }
              className={`inline-flex h-7 items-center rounded-sm px-2.5 text-xs transition-colors ${
                urlOutcome === '失败'
                  ? 'bg-ink text-ink-inverse font-medium'
                  : 'border border-line bg-surface text-ink hover:border-line-strong'
              }`}
            >
              仅失败
            </button>
            <button
              type="button"
              onClick={() =>
                updateFilterUrl({ has_signal: urlHasSignal ? null : 'true' })
              }
              className={`inline-flex h-7 items-center rounded-sm px-2.5 text-xs transition-colors ${
                urlHasSignal
                  ? 'bg-ink text-ink-inverse font-medium'
                  : 'border border-line bg-surface text-ink hover:border-line-strong'
              }`}
            >
              有不满信号
            </button>
            {urlSignal ? (
              <button
                type="button"
                onClick={() => updateFilterUrl({ signal: null })}
                className="inline-flex h-7 items-center rounded-sm bg-ink px-2.5 text-xs font-medium text-ink-inverse"
              >
                信号：{urlSignal} ×
              </button>
            ) : null}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                updateFilterUrl({ q: searchDraft.trim() || null });
              }}
              className="relative ml-auto flex items-center"
            >
              <Search
                className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-ink-muted"
                aria-hidden="true"
              />
              <input
                type="text"
                placeholder="搜索摘要或证据关键词…"
                value={searchDraft}
                onChange={(e) => setSearchDraft(e.target.value)}
                className="h-8 w-64 rounded-sm border border-line-strong bg-surface pl-8 pr-3 text-xs text-ink focus:border-accent focus:outline-none"
              />
            </form>
          </div>

          {convLoading ? (
            <div className="space-y-2">
              <div className="h-11 rounded-sm bg-surface-sunken" />
              <div className="h-11 rounded-sm bg-surface-sunken" />
              <div className="h-11 rounded-sm bg-surface-sunken" />
            </div>
          ) : convs.length === 0 ? (
            <EmptyBlock
              title="没有符合条件的会话"
              description="当前筛选条件下没有命中任何会话，可清空筛选条件重新查看。"
              action={
                <button
                  type="button"
                  onClick={() =>
                    updateFilterUrl({
                      outcome: null,
                      failure_type: null,
                      signal: null,
                      has_signal: null,
                      q: null,
                    })
                  }
                  className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                >
                  清空全部筛选
                </button>
              }
            />
          ) : (
            <div className="overflow-x-auto rounded-sm border border-line bg-surface">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="h-10 border-b border-line bg-surface-sunken text-xs font-medium text-ink-muted">
                    <th className="px-4 font-medium">会话 ID</th>
                    <th className="px-4 font-medium">诉求摘要</th>
                    <th className="px-4 text-right font-medium">轮数</th>
                    <th className="px-4 font-medium">结果</th>
                    <th className="px-4 text-right font-medium">信号数</th>
                  </tr>
                </thead>
                <tbody>
                  {convs.map((c) => (
                    <tr
                      key={c.conversation_id}
                      onClick={() => {
                        saveClusterReturnContext();
                        router.push(convHref(c.conversation_id));
                      }}
                      className="h-11 cursor-pointer border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                    >
                      <td className="px-4 font-mono text-xs text-ink-muted">
                        <Link
                          href={convHref(c.conversation_id)}
                          onClick={(e) => {
                            e.stopPropagation();
                            saveClusterReturnContext();
                          }}
                          className="hover:text-accent hover:underline"
                        >
                          {c.source_id}
                        </Link>
                      </td>
                      <td className="max-w-xs truncate px-4 text-ink">{c.task_summary}</td>
                      <td className="px-4 text-right text-ink-muted tabular-nums">
                        {c.turn_count}
                      </td>
                      <td className="px-4">
                        <StatusBadge variant={outcomeVariant(c.outcome)}>{c.outcome}</StatusBadge>
                      </td>
                      <td className="px-4 text-right text-ink-muted tabular-nums">
                        {c.signals.length}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {totalPages > 1 ? (
            <div className="flex items-center justify-between text-xs text-ink-muted tabular-nums">
              <span>
                第 {urlPage} / {totalPages} 页
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={urlPage <= 1}
                  aria-disabled={urlPage <= 1}
                  onClick={() => updateFilterUrl({ page: String(urlPage - 1) })}
                  className="h-7 rounded-sm border border-line-strong bg-surface px-2.5 text-ink disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  上一页
                </button>
                <button
                  type="button"
                  disabled={urlPage >= totalPages}
                  aria-disabled={urlPage >= totalPages}
                  onClick={() => updateFilterUrl({ page: String(urlPage + 1) })}
                  className="h-7 rounded-sm border border-line-strong bg-surface px-2.5 text-ink disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  下一页
                </button>
              </div>
            </div>
          ) : null}
        </section>
      </div>

      {/* sticky 320px 右栏 */}
      <aside className="sticky top-28 space-y-5">
        <div className="rounded-md border border-line bg-surface p-5 space-y-5">
          <div>
            <div className="text-xs text-ink-muted">所属大类</div>
            <div className="mt-1 text-sm font-medium text-ink">
              {parent_label ? (
                <Link
                  href={`/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(cluster.parent_id ?? '')}`}
                  className="hover:text-accent hover:underline"
                >
                  {parent_label}
                </Link>
              ) : (
                '一级顶层大类 / 虚拟归口'
              )}
            </div>
          </div>

          <div className="border-t border-line pt-4 space-y-2">
            {isDemo ? (
              <p className="text-[13px] text-ink-muted">示例报告不支持此操作</p>
            ) : (
              <>
                <button
                  type="button"
                  disabled={overrideBusy}
                  aria-disabled={overrideBusy}
                  onClick={() => void handleGenerateEvalCases()}
                  className="inline-flex h-9 w-full items-center justify-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  生成评测用例
                </button>
                <p className="text-xs text-ink-muted">从此簇提取失败对话构建可复测回归集。</p>
              </>
            )}
          </div>

          {!isDemo && clusterId !== '__other__' && peerClusters.length > 0 ? (
            <div className="border-t border-line pt-4 space-y-3">
              <div className="text-xs font-medium text-ink">结构调整（同步刷新看板）</div>
              <div className="space-y-2">
                <select
                  value={mergeTargetId}
                  onChange={(e) => setMergeTargetId(e.target.value)}
                  className="h-8 w-full rounded-sm border border-line-strong bg-surface px-2 text-xs text-ink"
                >
                  {peerClusters.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}（{p.size} 条）
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={overrideBusy}
                  aria-disabled={overrideBusy}
                  onClick={() => void handleMergeInto()}
                  className="inline-flex h-8 w-full items-center justify-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  合并到选中簇
                </button>
              </div>

              <button
                type="button"
                disabled={overrideBusy}
                aria-disabled={overrideBusy}
                onClick={() => void handleExcludeCluster()}
                className="inline-flex h-8 w-full items-center justify-center rounded-sm border border-line bg-surface px-3 text-xs text-ink-muted hover:border-danger hover:text-danger disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                从地图中排除此簇
              </button>
            </div>
          ) : null}
        </div>
      </aside>
    </div>
  );
}

export default function ClusterDetailPage() {
  return (
    <Suspense fallback={<div className="h-64 rounded-sm bg-surface-sunken" />}>
      <ClusterDetailContent />
    </Suspense>
  );
}
