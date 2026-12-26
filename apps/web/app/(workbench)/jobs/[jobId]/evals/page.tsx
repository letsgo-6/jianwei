'use client';

import { Download, FileCode2, RefreshCw, Sparkles, Undo2 } from 'lucide-react';
import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { EvalCasePane, REJECT_REASONS } from '@/components/domain/eval-case-pane';
import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import {
  generateJobEvalCases,
  getEvalCasesExportUrl,
  listJobEvalCases,
  patchEvalCase,
  type EvalCaseRead,
  type EvalCaseStats,
  type EvalCaseStatus,
  type EvalRubricPayload,
} from '@/lib/api/evalcases';
import { useJobProgressContext } from '@/lib/hooks/use-job-progress';

type FilterKind = 'all' | 'pending' | 'confirmed' | 'rejected';

interface UndoEntry {
  caseId: string;
  displayNo: number;
  prevStatus: EvalCaseStatus;
  prevRejectReason: string | null;
  prevRubric: EvalRubricPayload;
  prevEdited: boolean;
}

function parseFilterParam(raw: string | null): FilterKind {
  if (raw === 'pending' || raw === 'confirmed' || raw === 'rejected') return raw;
  return 'all';
}

function parseCaseParam(raw: string | null): number {
  if (!raw) return 0;
  const n = Number.parseInt(raw, 10);
  return Number.isFinite(n) && n > 0 ? n - 1 : 0;
}

function statusDotCls(status: EvalCaseStatus): string {
  if (status === 'confirmed') return 'bg-success';
  if (status === 'rejected') return 'bg-danger';
  return 'bg-ink-disabled';
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return target.isContentEditable;
}

function EvalWorkbenchContent() {
  const params = useParams<{ jobId: string }>();
  const searchParams = useSearchParams();
  const jobId = params?.jobId ?? '';
  const { job } = useJobProgressContext(jobId);
  const isDemo = Boolean(job?.is_demo);

  const [items, setItems] = useState<EvalCaseRead[]>([]);
  const [stats, setStats] = useState<EvalCaseStats | null>(null);
  const [filter, setFilter] = useState<FilterKind>(() =>
    parseFilterParam(searchParams.get('filter')),
  );
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const initialCaseIndexRef = useRef<number>(parseCaseParam(searchParams.get('case')));
  const skippedOrderRef = useRef<Record<string, number>>({});
  const skipSeqRef = useRef<number>(1);

  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [editing, setEditing] = useState(false);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [undoStack, setUndoStack] = useState<UndoEntry[]>([]);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const caseStartedAtRef = useRef<number>(Date.now());
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => setToastMsg(null), 2200);
  }, []);

  const loadData = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await listJobEvalCases(jobId);
      setItems(res.items);
      setStats(res.stats);
      if (res.items.length > 0) {
        const initIdx = Math.min(initialCaseIndexRef.current, res.items.length - 1);
        setSelectedId((prev) =>
          prev && res.items.some((x) => x.id === prev) ? prev : res.items[initIdx].id,
        );
      } else {
        setSelectedId(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '评测用例加载失败');
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // 有界按过滤与跳过顺序排列队列
  const visibleItems = useMemo(() => {
    const filtered = items.filter((item) => {
      if (filter === 'pending') return item.status === 'draft';
      if (filter === 'confirmed') return item.status === 'confirmed';
      if (filter === 'rejected') return item.status === 'rejected';
      return true;
    });
    return [...filtered].sort((a, b) => {
      const sa = skippedOrderRef.current[a.id] ?? 0;
      const sb = skippedOrderRef.current[b.id] ?? 0;
      if (sa !== sb) return sa - sb;
      return 0;
    });
  }, [items, filter]);

  const activeIndex = useMemo(() => {
    if (visibleItems.length === 0) return -1;
    const found = selectedId ? visibleItems.findIndex((item) => item.id === selectedId) : -1;
    return found >= 0 ? found : 0;
  }, [visibleItems, selectedId]);

  const activeCase = activeIndex >= 0 ? visibleItems[activeIndex] : null;

  useEffect(() => {
    caseStartedAtRef.current = Date.now();
    setEditing(false);
    setRejectOpen(false);
  }, [activeCase?.id]);

  // URL 查询同步（?case=N&filter=...）
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const next = new URLSearchParams(window.location.search);
    if (activeIndex >= 0) {
      next.set('case', String(activeIndex + 1));
    } else {
      next.delete('case');
    }
    if (filter === 'all') {
      next.delete('filter');
    } else {
      next.set('filter', filter);
    }
    const qs = next.toString();
    const targetUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}`;
    if (targetUrl !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState(null, '', targetUrl);
    }
  }, [activeIndex, filter]);

  const moveRelative = useCallback(
    (delta: number) => {
      if (visibleItems.length === 0) return;
      const nextIdx = Math.max(0, Math.min(visibleItems.length - 1, activeIndex + delta));
      setSelectedId(visibleItems[nextIdx].id);
    },
    [activeIndex, visibleItems],
  );

  const applyDecision = useCallback(
    async (
      targetCase: EvalCaseRead,
      nextStatus: EvalCaseStatus,
      options?: {
        rejectReason?: string | null;
        rubric?: EvalRubricPayload;
        advanceNext?: boolean;
      },
    ) => {
      setSubmitting(true);
      setActionError(null);
      const elapsedMs = Math.max(50, Date.now() - caseStartedAtRef.current);

      const undoItem: UndoEntry = {
        caseId: targetCase.id,
        displayNo: activeIndex + 1,
        prevStatus: targetCase.status,
        prevRejectReason: targetCase.reject_reason,
        prevRubric: targetCase.rubric,
        prevEdited: targetCase.edited,
      };

      const nextNeighbourId =
        visibleItems[activeIndex + 1]?.id ?? visibleItems[activeIndex - 1]?.id ?? null;

      try {
        const res = await patchEvalCase(targetCase.id, {
          status: nextStatus,
          reject_reason: options?.rejectReason ?? null,
          rubric: options?.rubric,
          review_ms: elapsedMs,
        });
        setItems((prev) => prev.map((it) => (it.id === res.case.id ? res.case : it)));
        setStats(res.stats);
        setUndoStack((prev) => [...prev.slice(-19), undoItem]);
        setRejectOpen(false);
        setEditing(false);

        if (options?.advanceNext && nextNeighbourId) {
          setSelectedId(nextNeighbourId);
        } else {
          setSelectedId(res.case.id);
        }
      } catch (err) {
        setActionError(err instanceof Error ? err.message : '更新用例状态失败');
      } finally {
        setSubmitting(false);
      }
    },
    [activeIndex, visibleItems],
  );

  const handleSkip = useCallback(async () => {
    if (!activeCase || submitting) return;
    skippedOrderRef.current[activeCase.id] = skipSeqRef.current++;
    const nextNeighbour =
      visibleItems[activeIndex + 1]?.id ?? visibleItems[0]?.id ?? activeCase.id;
    if (activeCase.status !== 'draft') {
      await applyDecision(activeCase, 'draft', { advanceNext: true });
    } else {
      setSelectedId(nextNeighbour);
      showToast('已跳过并移至当前队列末尾');
    }
  }, [activeCase, activeIndex, applyDecision, showToast, submitting, visibleItems]);

  const handleUndo = useCallback(async () => {
    if (submitting || undoStack.length === 0) return;
    const latest = undoStack[undoStack.length - 1];
    setSubmitting(true);
    setActionError(null);
    try {
      const res = await patchEvalCase(latest.caseId, {
        status: latest.prevStatus,
        reject_reason: latest.prevRejectReason,
        rubric: latest.prevRubric,
        edited: latest.prevEdited,
      });
      setItems((prev) => prev.map((it) => (it.id === res.case.id ? res.case : it)));
      setStats(res.stats);
      setUndoStack((prev) => prev.slice(0, -1));
      setSelectedId(res.case.id);
      showToast(`已撤销第 ${latest.displayNo} 条`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '撤销操作失败');
    } finally {
      setSubmitting(false);
    }
  }, [showToast, submitting, undoStack]);

  const handleGenerateNow = async () => {
    if (!jobId) return;
    setGenerating(true);
    setActionError(null);
    try {
      const res = await generateJobEvalCases(jobId, { max_cases: 50 });
      await loadData();
      showToast(
        `已生成 ${res.created_count} 条主用例（簇内去重折叠 ${res.dedup_folded_count} 条）`,
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '生成评测用例失败');
    } finally {
      setGenerating(false);
    }
  };

  // §7.2 评测工作台键盘流监听
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;

      if (mod && event.key.toLowerCase() === 'z' && !editing && !isDemo) {
        event.preventDefault();
        void handleUndo();
        return;
      }

      if (event.key === 'Escape') {
        if (rejectOpen) {
          event.preventDefault();
          setRejectOpen(false);
          return;
        }
        if (editing) {
          event.preventDefault();
          setEditing(false);
          return;
        }
      }

      if (isEditableTarget(event.target)) {
        return;
      }

      if (!activeCase || submitting) return;

      if (rejectOpen && !isDemo) {
        if (['1', '2', '3', '4'].includes(event.key)) {
          const reason = REJECT_REASONS[Number(event.key) - 1];
          if (reason) {
            event.preventDefault();
            void applyDecision(activeCase, 'rejected', {
              rejectReason: reason,
              advanceNext: true,
            });
          }
          return;
        }
      }

      const lower = event.key.toLowerCase();
      if (lower === 'j' || event.key === 'ArrowDown') {
        event.preventDefault();
        moveRelative(1);
      } else if (lower === 'k' || event.key === 'ArrowUp') {
        event.preventDefault();
        moveRelative(-1);
      } else if (isDemo) {
        return;
      } else if (event.key === 'Enter' && mod) {
        event.preventDefault();
        void applyDecision(activeCase, 'confirmed', { advanceNext: false });
      } else if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        void applyDecision(activeCase, 'confirmed', { advanceNext: true });
      } else if (lower === 'e') {
        event.preventDefault();
        setRejectOpen(false);
        setEditing(true);
      } else if (lower === 'x') {
        event.preventDefault();
        setEditing(false);
        setRejectOpen((prev) => !prev);
      } else if (lower === 's') {
        event.preventDefault();
        void handleSkip();
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [
    activeCase,
    applyDecision,
    editing,
    handleSkip,
    handleUndo,
    isDemo,
    moveRelative,
    rejectOpen,
    submitting,
  ]);

  if (loading && items.length === 0) {
    return (
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_1fr]">
        <div className="h-[460px] rounded-sm border border-line bg-surface-sunken" />
        <div className="h-[460px] rounded-sm border border-line bg-surface-sunken" />
      </div>
    );
  }

  if (error) {
    return (
      <EmptyBlock
        title="评测集工作台暂不可用"
        description={error}
        action={
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            重新加载
          </button>
        }
      />
    );
  }

  const totalPrimary = stats?.total_primary ?? 0;
  const confirmedCount = stats?.confirmed_count ?? 0;
  const draftCount = stats?.draft_count ?? 0;
  const rejectedCount = stats?.rejected_count ?? 0;
  const progressPct = totalPrimary > 0 ? Math.round((confirmedCount / totalPrimary) * 100) : 0;

  if (totalPrimary === 0) {
    return (
      <EmptyBlock
        title="还没有评测用例"
        description="在簇详情里点「生成评测用例」，或直接在下方从当前任务的失败簇一键抽取生成。"
        action={
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={generating}
              aria-disabled={generating}
              onClick={() => void handleGenerateNow()}
              className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
            >
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              {generating ? '生成中…' : '立即生成评测用例'}
            </button>
            <Link
              href={`/jobs/${encodeURIComponent(jobId)}/map`}
              className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
            >
              去意图地图
            </Link>
          </div>
        }
      />
    );
  }

  return (
    <div className="flex min-h-[calc(100vh-140px)] flex-col justify-between gap-4">
      {actionError ? (
        <div
          role="alert"
          className="rounded-sm border border-danger/40 bg-danger-wash px-4 py-2 text-xs text-danger"
        >
          {actionError}
        </div>
      ) : null}

      <div className="grid flex-1 grid-cols-1 gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
        {/* 左 320px：进度 + 状态筛选 chips + 44px 列表行 */}
        <aside className="flex flex-col rounded-sm border border-line bg-surface">
          <div className="space-y-3 border-b border-line p-4">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-ink tabular-nums">
                已确认 {confirmedCount} / 共 {totalPrimary}
              </span>
              <span className="font-mono text-ink-muted tabular-nums">
                通过率 {((stats?.approval_rate ?? 0) * 100).toFixed(0)}%
              </span>
            </div>

            <div className="h-1 w-full overflow-hidden rounded-xs bg-surface-sunken">
              <div
                className="h-full bg-accent transition-all duration-200"
                style={{ width: `${progressPct}%` }}
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink-muted">
              <span>簇内去重已折叠 {stats?.dedup_folded_count ?? 0} 条</span>
              {stats?.avg_review_ms ? (
                <span className="font-mono tabular-nums">
                  均值 {(stats.avg_review_ms / 1000).toFixed(1)}s/条
                </span>
              ) : null}
            </div>

            <div className="grid grid-cols-2 gap-1.5 pt-1">
              {(
                [
                  { key: 'all', label: `全部 ${totalPrimary}` },
                  { key: 'pending', label: `待审 ${draftCount}` },
                  { key: 'confirmed', label: `已确认 ${confirmedCount}` },
                  { key: 'rejected', label: `已驳回 ${rejectedCount}` },
                ] as const
              ).map((chip) => (
                <button
                  key={chip.key}
                  type="button"
                  onClick={() => setFilter(chip.key)}
                  className={`rounded-sm border px-2 py-1 text-left text-xs font-medium ${
                    filter === chip.key
                      ? 'border-accent bg-accent-wash text-accent'
                      : 'border-line bg-surface-sunken text-ink-muted hover:text-ink'
                  }`}
                >
                  {chip.label}
                </button>
              ))}
            </div>
          </div>

          <div className="max-h-[580px] flex-1 divide-y divide-line overflow-y-auto">
            {visibleItems.length === 0 ? (
              <div className="px-4 py-10 text-center text-xs text-ink-muted">
                当前筛选下没有用例
              </div>
            ) : (
              visibleItems.map((item, idx) => {
                const isSelected = activeCase?.id === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setSelectedId(item.id)}
                    className={`flex h-11 w-full items-center gap-2.5 px-3.5 text-left transition-colors ${
                      isSelected ? 'bg-surface-selected' : 'hover:bg-surface-hover'
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${statusDotCls(item.status)}`}
                      aria-hidden="true"
                    />
                    <span className="w-7 shrink-0 font-mono text-xs text-ink-muted tabular-nums">
                      {idx + 1}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-xs text-ink">{item.input}</span>
                    {item.duplicate_count > 0 ? (
                      <StatusBadge variant="neutral">+{item.duplicate_count}</StatusBadge>
                    ) : null}
                  </button>
                );
              })
            )}
          </div>
        </aside>

        {/* 右侧：816px 用例详情与 Rubric 编辑器 */}
        <section className="rounded-sm border border-line bg-surface p-6">
          {activeCase ? (
            <EvalCasePane
              evalCase={activeCase}
              index={activeIndex}
              total={visibleItems.length}
              editing={editing}
              rejectOpen={rejectOpen}
              submitting={submitting}
              readOnly={isDemo}
              onConfirmAndNext={() =>
                void applyDecision(activeCase, 'confirmed', { advanceNext: true })
              }
              onStartEdit={() => {
                setRejectOpen(false);
                setEditing(true);
              }}
              onCancelEdit={() => setEditing(false)}
              onSaveEdit={async (rubric) => {
                await applyDecision(activeCase, 'confirmed', {
                  rubric,
                  advanceNext: false,
                });
              }}
              onToggleReject={(open) => {
                setEditing(false);
                setRejectOpen(open);
              }}
              onSubmitReject={async (reason) => {
                await applyDecision(activeCase, 'rejected', {
                  rejectReason: reason,
                  advanceNext: true,
                });
              }}
            />
          ) : (
            <EmptyBlock
              title="当前队列暂无待处理用例"
              description="可切换左侧状态筛选查看已确认或已驳回的用例，或导出当前成果。"
              action={
                <button
                  type="button"
                  onClick={() => setFilter('all')}
                  className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                >
                  查看全部用例
                </button>
              }
            />
          )}
        </section>
      </div>

      {/* 底部 sticky ACTIONBAR 56px：键盘提示 + 撤销 + 导出 JSONL & promptfoo.yaml */}
      <footer className="sticky bottom-0 z-10 flex min-h-[56px] flex-wrap items-center justify-between gap-3 rounded-sm border border-line bg-surface px-5 py-2.5">
        <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
          <span>
            <kbd className="rounded-xs border border-line-strong bg-surface-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink">
              J/K
            </kbd>{' '}
            切换
          </span>
          {!isDemo ? (
            <>
              <span>
                <kbd className="rounded-xs border border-line-strong bg-surface-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink">
                  ↵
                </kbd>{' '}
                确认下一条
              </span>
              <span>
                <kbd className="rounded-xs border border-line-strong bg-surface-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink">
                  E
                </kbd>{' '}
                编辑
              </span>
              <span>
                <kbd className="rounded-xs border border-line-strong bg-surface-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink">
                  X
                </kbd>{' '}
                驳回
              </span>
              <span>
                <kbd className="rounded-xs border border-line-strong bg-surface-sunken px-1.5 py-0.5 font-mono text-[11px] text-ink">
                  S
                </kbd>{' '}
                跳过
              </span>
              <button
                type="button"
                disabled={undoStack.length === 0 || submitting}
                aria-disabled={undoStack.length === 0 || submitting}
                onClick={() => void handleUndo()}
                className="inline-flex items-center gap-1 rounded-xs border border-line px-2 py-0.5 text-xs text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                <Undo2 className="h-3 w-3" aria-hidden="true" />
                撤销 <span className="font-mono text-[11px] text-ink-muted">⌘Z</span>
              </button>
            </>
          ) : (
            <span className="text-[13px] text-ink-muted">示例报告不支持审核修改，可浏览并导出</span>
          )}
          {toastMsg ? <span className="font-medium text-accent">{toastMsg}</span> : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href={getEvalCasesExportUrl(jobId, 'promptfoo', confirmedCount > 0 ? 'confirmed' : 'all')}
            download
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
          >
            <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
            下载 promptfoo.yaml
          </a>
          <a
            href={getEvalCasesExportUrl(jobId, 'jsonl', confirmedCount > 0 ? 'confirmed' : 'all')}
            download
            className="inline-flex h-8 items-center gap-1.5 rounded-sm bg-accent px-3.5 text-xs font-medium text-ink-inverse hover:bg-accent-hover"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            {confirmedCount > 0
              ? `导出已确认的 ${confirmedCount} 条 (.jsonl)`
              : `导出全部 ${totalPrimary} 条草稿 (.jsonl)`}
          </a>
        </div>
      </footer>
    </div>
  );
}

export default function JobEvalsPage() {
  return (
    <Suspense
      fallback={
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_1fr]">
          <div className="h-96 rounded-sm border border-line bg-surface-sunken" />
          <div className="h-96 rounded-sm border border-line bg-surface-sunken" />
        </div>
      }
    >
      <EvalWorkbenchContent />
    </Suspense>
  );
}
