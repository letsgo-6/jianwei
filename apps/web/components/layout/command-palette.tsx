'use client';

import {
  ClipboardCheck,
  Database,
  FileUp,
  LayoutDashboard,
  MessageSquareText,
  Search,
  Settings,
  Sparkles,
  X,
} from 'lucide-react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { getEffectiveClusters } from '@/lib/api/clusters';
import { apiFetch } from '@/lib/api/client';
import { listJobs } from '@/lib/api/jobs';

interface ConversationSearchItem {
  conversation_id: string;
  source_id: string;
  job_id: string | null;
  task_summary: string;
  outcome: string | null;
}

interface PaletteItem {
  id: string;
  group: '会话' | '簇' | '页面';
  label: string;
  sublabel?: string;
  href: string;
  icon: 'page' | 'cluster' | 'conv';
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

interface CommandPaletteProps {
  helpOpen: boolean;
  onHelpOpenChange: (open: boolean) => void;
}

/**
 * 全局快捷键与 ⌘K 命令面板（04 §7.1 & §7.5）：
 * - ⌘K / Ctrl+K 搜索会话 ID / 簇名 / 页面直达
 * - G + O/M/C/E/H 双键导航（800ms 等待窗口）
 * - ? 快捷键帮助浮层
 */
export function CommandPalette({ helpOpen, onHelpOpenChange }: CommandPaletteProps) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();

  const [paletteOpen, setPaletteOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIdx, setActiveIdx] = useState(0);
  const [gPending, setGPending] = useState(false);

  const [fallbackJobId, setFallbackJobId] = useState<string>('demo');
  const [clusters, setClusters] = useState<Array<{ id: string; label: string; size: number; parentLabel?: string }>>([]);
  const [convResults, setConvResults] = useState<ConversationSearchItem[]>([]);
  const [searching, setSearching] = useState(false);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);
  const gTimerRef = useRef<number | null>(null);

  // 从当前路由提取上下文 jobId
  const activeJobId = useMemo(() => {
    const match = pathname.match(/^\/jobs\/([^/]+)/);
    if (match?.[1]) return decodeURIComponent(match[1]);
    const fromQuery = searchParams.get('job_id');
    if (fromQuery) return fromQuery;
    return fallbackJobId;
  }, [fallbackJobId, pathname, searchParams]);

  // 预取默认可跳转任务 ID（优先最新成功任务，回退 demo）
  useEffect(() => {
    let cancelled = false;
    void listJobs()
      .then((res) => {
        if (cancelled) return;
        const preferred =
          res.items.find((j) => !j.is_demo && j.status === 'succeeded') ??
          res.items.find((j) => j.id === 'demo') ??
          res.items[0];
        if (preferred) setFallbackJobId(preferred.id);
      })
      .catch(() => {
        // 保持 fallback = 'demo'
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const closePalette = useCallback(() => {
    setPaletteOpen(false);
    setQuery('');
    setActiveIdx(0);
    const prev = prevFocusRef.current;
    prevFocusRef.current = null;
    if (prev && typeof prev.focus === 'function') {
      window.requestAnimationFrame(() => prev.focus());
    }
  }, []);

  const openPalette = useCallback(() => {
    if (typeof document !== 'undefined') {
      prevFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
    }
    onHelpOpenChange(false);
    setPaletteOpen(true);
    setActiveIdx(0);
    window.requestAnimationFrame(() => inputRef.current?.focus());
  }, [onHelpOpenChange]);

  // 打开命令面板时加载当前任务有效簇列表
  useEffect(() => {
    if (!paletteOpen || !activeJobId) return;
    let cancelled = false;
    void getEffectiveClusters(activeJobId)
      .then((tree) => {
        if (cancelled) return;
        const flat: Array<{ id: string; label: string; size: number; parentLabel?: string }> = [];
        for (const g of tree.level2) {
          flat.push({ id: g.id, label: g.label, size: g.size });
          for (const ch of g.children) {
            flat.push({ id: ch.id, label: ch.label, size: ch.size, parentLabel: g.label });
          }
        }
        for (const ch of tree.other_bucket.children) {
          flat.push({ id: ch.id, label: ch.label, size: ch.size, parentLabel: '其他' });
        }
        setClusters(flat);
      })
      .catch(() => {
        if (!cancelled) setClusters([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeJobId, paletteOpen]);

  // 防抖检索会话 ID / 摘要
  useEffect(() => {
    if (!paletteOpen) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setConvResults([]);
      setSearching(false);
      return;
    }
    let cancelled = false;
    setSearching(true);
    const timer = window.setTimeout(async () => {
      try {
        const sp = new URLSearchParams({ q: trimmed, limit: '5' });
        if (activeJobId) sp.set('job_id', activeJobId);
        const res = await apiFetch<{ items: ConversationSearchItem[] }>(
          `/conversations/search?${sp.toString()}`,
        );
        if (!cancelled) setConvResults(res.items);
      } catch {
        if (!cancelled) setConvResults([]);
      } finally {
        if (!cancelled) setSearching(false);
      }
    }, 160);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeJobId, paletteOpen, query]);

  // 构建三组结果（每组最多 5 条）
  const groupedItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    const pages: PaletteItem[] = [
      { id: 'pg-home', group: '页面', label: '工作台', sublabel: '/', href: '/', icon: 'page' },
      {
        id: 'pg-overview',
        group: '页面',
        label: '洞察看板（当前报告）',
        sublabel: `/jobs/${activeJobId}/overview`,
        href: `/jobs/${encodeURIComponent(activeJobId)}/overview`,
        icon: 'page',
      },
      {
        id: 'pg-map',
        group: '页面',
        label: '意图地图',
        sublabel: `/jobs/${activeJobId}/map`,
        href: `/jobs/${encodeURIComponent(activeJobId)}/map`,
        icon: 'page',
      },
      {
        id: 'pg-opp',
        group: '页面',
        label: '机会排序与需求卡片',
        sublabel: `/jobs/${activeJobId}/opportunities`,
        href: `/jobs/${encodeURIComponent(activeJobId)}/opportunities`,
        icon: 'page',
      },
      {
        id: 'pg-job-evals',
        group: '页面',
        label: '回归评测工作台',
        sublabel: `/jobs/${activeJobId}/evals`,
        href: `/jobs/${encodeURIComponent(activeJobId)}/evals`,
        icon: 'page',
      },
      { id: 'pg-import', group: '页面', label: '导入对话日志', sublabel: '/import', href: '/import', icon: 'page' },
      { id: 'pg-datasets', group: '页面', label: '数据集资产', sublabel: '/datasets', href: '/datasets', icon: 'page' },
      { id: 'pg-evals', group: '页面', label: '评测集与校准档案', sublabel: '/evals', href: '/evals', icon: 'page' },
      { id: 'pg-settings', group: '页面', label: '系统设置', sublabel: '/settings', href: '/settings', icon: 'page' },
    ];

    const matchedPages = (
      q ? pages.filter((p) => p.label.toLowerCase().includes(q) || (p.sublabel ?? '').toLowerCase().includes(q)) : pages
    ).slice(0, 5);

    const matchedClusters: PaletteItem[] = clusters
      .filter((c) => !q || c.label.toLowerCase().includes(q) || (c.parentLabel ?? '').toLowerCase().includes(q))
      .slice(0, 5)
      .map((c) => ({
        id: `cl-${c.id}`,
        group: '簇',
        label: c.label,
        sublabel: `${c.parentLabel ? `${c.parentLabel} · ` : ''}${c.size} 条会话`,
        href: `/jobs/${encodeURIComponent(activeJobId)}/clusters/${encodeURIComponent(c.id)}`,
        icon: 'cluster',
      }));

    const matchedConvs: PaletteItem[] = convResults.slice(0, 5).map((cv) => ({
      id: `cv-${cv.conversation_id}`,
      group: '会话',
      label: cv.source_id,
      sublabel: cv.task_summary || cv.conversation_id,
      href: `/conversations/${encodeURIComponent(cv.conversation_id)}${
        cv.job_id ? `?job_id=${encodeURIComponent(cv.job_id)}` : ''
      }`,
      icon: 'conv',
    }));

    return [
      { title: '会话' as const, items: matchedConvs },
      { title: '簇' as const, items: matchedClusters },
      { title: '页面' as const, items: matchedPages },
    ].filter((g) => g.items.length > 0);
  }, [activeJobId, clusters, convResults, query]);

  const flatItems = useMemo(() => groupedItems.flatMap((g) => g.items), [groupedItems]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query, paletteOpen]);

  const navigateItem = useCallback(
    (item: PaletteItem) => {
      closePalette();
      router.push(item.href);
    },
    [closePalette, router],
  );

  // 全局键盘监听：⌘K / Ctrl+K、G 前缀双键导航、? 浮层、Esc
  useEffect(() => {
    const clearGPending = () => {
      setGPending(false);
      if (gTimerRef.current !== null) {
        window.clearTimeout(gTimerRef.current);
        gTimerRef.current = null;
      }
    };

    const onKeyDown = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      const keyLower = e.key.toLowerCase();

      if (mod && keyLower === 'k') {
        e.preventDefault();
        clearGPending();
        if (paletteOpen) closePalette();
        else openPalette();
        return;
      }

      if (e.key === 'Escape') {
        clearGPending();
        if (paletteOpen) {
          e.preventDefault();
          closePalette();
          return;
        }
        if (helpOpen) {
          e.preventDefault();
          onHelpOpenChange(false);
          return;
        }
      }

      if (paletteOpen) return;
      if (isEditableTarget(e.target) || mod || e.altKey) return;

      if (e.key === '?') {
        e.preventDefault();
        clearGPending();
        onHelpOpenChange(!helpOpen);
        return;
      }

      if (gPending) {
        clearGPending();
        const target = activeJobId || 'demo';
        if (keyLower === 'h') {
          e.preventDefault();
          router.push('/');
        } else if (keyLower === 'o') {
          e.preventDefault();
          router.push(`/jobs/${encodeURIComponent(target)}/overview`);
        } else if (keyLower === 'm') {
          e.preventDefault();
          router.push(`/jobs/${encodeURIComponent(target)}/map`);
        } else if (keyLower === 'c') {
          e.preventDefault();
          router.push(`/jobs/${encodeURIComponent(target)}/opportunities`);
        } else if (keyLower === 'e') {
          e.preventDefault();
          router.push(`/jobs/${encodeURIComponent(target)}/evals`);
        }
        return;
      }

      if (keyLower === 'g' && !e.shiftKey) {
        setGPending(true);
        if (gTimerRef.current !== null) window.clearTimeout(gTimerRef.current);
        gTimerRef.current = window.setTimeout(() => {
          setGPending(false);
          gTimerRef.current = null;
        }, 800);
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (gTimerRef.current !== null) window.clearTimeout(gTimerRef.current);
    };
  }, [activeJobId, closePalette, gPending, helpOpen, onHelpOpenChange, openPalette, paletteOpen, router]);

  let cursor = -1;

  return (
    <>
      {/* G 前缀键等待提示条（04 §7.1） */}
      {gPending ? (
        <div
          role="status"
          className="fixed bottom-6 left-1/2 z-toast -translate-x-1/2 rounded-sm bg-ink px-4 py-2 text-xs text-ink-inverse shadow-popover"
        >
          <span className="font-mono font-semi">G</span> … 等待第二个键（O 概览 · M 地图 · C 机会 · E 评测集 · H 工作台）
        </div>
      ) : null}

      {/* ⌘K 全局命令面板（04 §7.5：宽 560，最大高 420，top 18vh，shadow-modal，圆角 6px） */}
      {paletteOpen ? (
        <div
          className="fixed inset-0 z-command flex items-start justify-center bg-ink/20 pt-[18vh]"
          onClick={closePalette}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="全局命令面板"
            onClick={(e) => e.stopPropagation()}
            className="flex max-h-[420px] w-[560px] max-w-[calc(100vw-32px)] flex-col overflow-hidden rounded-md border border-line bg-surface shadow-modal"
          >
            <div className="flex h-12 shrink-0 items-center gap-2.5 border-b border-line px-4">
              <Search className="h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
              <input
                ref={inputRef}
                type="text"
                placeholder="搜索会话 ID、意图簇名或跳转页面…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    if (flatItems.length > 0) setActiveIdx((prev) => (prev + 1) % flatItems.length);
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    if (flatItems.length > 0) {
                      setActiveIdx((prev) => (prev - 1 + flatItems.length) % flatItems.length);
                    }
                  } else if (e.key === 'Enter' && flatItems[activeIdx]) {
                    e.preventDefault();
                    navigateItem(flatItems[activeIdx]);
                  }
                }}
                className="h-full flex-1 bg-transparent text-sm text-ink placeholder:text-ink-muted focus:outline-none"
              />
              <button
                type="button"
                onClick={closePalette}
                aria-label="关闭命令面板"
                className="rounded-xs border border-line bg-surface-sunken px-1.5 py-0.5 font-mono text-2xs text-ink-muted hover:text-ink"
              >
                Esc
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-2">
              {searching ? (
                <div className="px-3 py-6 text-center text-xs text-ink-muted">正在检索会话…</div>
              ) : flatItems.length === 0 ? (
                <div className="px-4 py-8 text-center text-xs text-ink-muted">
                  没有匹配的会话。试试去掉时间范围，或用会话 ID 精确查找。
                </div>
              ) : (
                groupedItems.map((group) => (
                  <div key={group.title} className="mb-2 last:mb-0">
                    <div className="px-3 py-1 text-2xs font-medium tracking-[0.04em] text-ink-muted">
                      {group.title}
                    </div>
                    {group.items.map((item) => {
                      cursor += 1;
                      const isActive = cursor === activeIdx;
                      const rowIdx = cursor;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onMouseEnter={() => setActiveIdx(rowIdx)}
                          onClick={() => navigateItem(item)}
                          className={`flex w-full items-center justify-between gap-3 rounded-sm px-3 py-2 text-left text-sm transition-colors ${
                            isActive ? 'bg-surface-selected text-ink' : 'text-ink hover:bg-surface-hover'
                          }`}
                        >
                          <div className="flex min-w-0 items-center gap-2.5">
                            {item.icon === 'conv' ? (
                              <MessageSquareText className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden="true" />
                            ) : item.icon === 'cluster' ? (
                              <Sparkles className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                            ) : item.id === 'pg-home' ? (
                              <LayoutDashboard className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                            ) : item.id === 'pg-import' ? (
                              <FileUp className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                            ) : item.id === 'pg-datasets' ? (
                              <Database className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                            ) : item.id === 'pg-evals' || item.id === 'pg-job-evals' ? (
                              <ClipboardCheck className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                            ) : (
                              <Settings className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
                            )}
                            <span
                              className={`truncate ${
                                item.icon === 'conv' ? 'font-mono text-xs font-medium' : 'font-medium'
                              }`}
                            >
                              {item.label}
                            </span>
                          </div>
                          {item.sublabel ? (
                            <span className="max-w-[220px] truncate text-xs text-ink-muted">
                              {item.sublabel}
                            </span>
                          ) : null}
                        </button>
                      );
                    })}
                  </div>
                ))
              )}
            </div>

            <div className="flex items-center justify-between border-t border-line bg-surface-sunken px-4 py-2 text-2xs text-ink-muted">
              <span>↑↓ 选择 · ↵ 跳转 · Esc 关闭</span>
              <span>当前上下文任务：{activeJobId}</span>
            </div>
          </div>
        </div>
      ) : null}

      {/* ? 全局快捷键帮助浮层 */}
      {helpOpen ? (
        <div
          className="fixed inset-0 z-modal flex items-center justify-center bg-ink/20 p-4"
          onClick={() => onHelpOpenChange(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="快捷键帮助"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-[520px] rounded-md border border-line bg-surface p-6 shadow-modal"
          >
            <div className="flex items-center justify-between border-b border-line pb-3">
              <h2 className="font-display text-lg font-semi text-ink">快捷键一览</h2>
              <button
                type="button"
                onClick={() => onHelpOpenChange(false)}
                aria-label="关闭快捷键帮助"
                className="inline-flex h-7 w-7 items-center justify-center rounded-sm text-ink-muted hover:bg-surface-hover hover:text-ink"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-5 sm:grid-cols-2">
              <div className="space-y-2">
                <h3 className="text-xs font-medium text-ink-muted">全局导航</h3>
                <ul className="space-y-1.5 text-xs">
                  {[
                    ['⌘K / Ctrl+K', '打开命令面板'],
                    ['G 然后 H', '回工作台'],
                    ['G 然后 O', '洞察看板'],
                    ['G 然后 M', '意图地图'],
                    ['G 然后 C', '机会排序'],
                    ['G 然后 E', '评测集工作台'],
                    ['?', '切换此帮助'],
                  ].map(([k, desc]) => (
                    <li key={k} className="flex items-center justify-between gap-2">
                      <span className="text-ink">{desc}</span>
                      <kbd className="rounded-xs border border-line bg-surface-sunken px-1.5 py-0.5 font-mono text-2xs text-ink">
                        {k}
                      </kbd>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="space-y-2">
                <h3 className="text-xs font-medium text-ink-muted">评测审核台</h3>
                <ul className="space-y-1.5 text-xs">
                  {[
                    ['J / K', '下一条 / 上一条'],
                    ['↵', '确认并下一条'],
                    ['E', '编辑 Rubric'],
                    ['X (1–4)', '驳回并选原因'],
                    ['S', '跳过到末尾'],
                    ['⌘Z / Ctrl+Z', '撤销上一条审核'],
                  ].map(([k, desc]) => (
                    <li key={k} className="flex items-center justify-between gap-2">
                      <span className="text-ink">{desc}</span>
                      <kbd className="rounded-xs border border-line bg-surface-sunken px-1.5 py-0.5 font-mono text-2xs text-ink">
                        {k}
                      </kbd>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
