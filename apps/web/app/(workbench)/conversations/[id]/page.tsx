'use client';

import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { ArrowLeft, ArrowRight, Check, Copy, RefreshCw } from 'lucide-react';
import { Suspense, useCallback, useEffect, useState } from 'react';

import { HighlightedText } from '@/components/domain/highlighted-text';
import { StatusBadge } from '@/components/primitives/status-badge';
import { formatDateTime } from '@/lib/format';
import {
  FAILURE_TYPE_LABELS,
  getConversationDetail,
  type ConversationDetailResponse,
} from '@/lib/api/insights';

function outcomeVariant(outcome: string) {
  if (outcome === '成功') return 'success' as const;
  if (outcome === '失败') return 'danger' as const;
  if (outcome === '部分成功') return 'warn' as const;
  return 'neutral' as const;
}

function ConversationDetailContent() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();

  const conversationId = params?.id ?? '';
  const jobId = searchParams.get('job_id');
  const clusterId = searchParams.get('cluster_id') ?? searchParams.get('cluster');

  const [data, setData] = useState<ConversationDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [savedBackHref, setSavedBackHref] = useState<string | null>(null);

  const loadDetail = useCallback(async () => {
    if (!conversationId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await getConversationDetail(conversationId, { jobId, clusterId });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '会话原文没能加载。');
    } finally {
      setLoading(false);
    }
  }, [clusterId, conversationId, jobId]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  const navigateSibling = useCallback(
    (targetConvId: string | null) => {
      if (!targetConvId) return;
      const sp = new URLSearchParams();
      if (jobId || data?.job_id) sp.set('job_id', jobId ?? data?.job_id ?? '');
      if (clusterId || data?.cluster?.cluster_id) {
        sp.set('cluster_id', clusterId ?? data?.cluster?.cluster_id ?? '');
      }
      const qs = sp.toString();
      router.push(
        `/conversations/${encodeURIComponent(targetConvId)}${qs ? `?${qs}` : ''}`,
      );
    },
    [clusterId, data?.cluster?.cluster_id, data?.job_id, jobId, router],
  );

  // 04 §4.7：上下箭头切换上一条 / 下一条会话
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      ) {
        return;
      }
      if (e.key === 'ArrowUp' && data?.prev_conversation_id) {
        e.preventDefault();
        navigateSibling(data.prev_conversation_id);
      } else if (e.key === 'ArrowDown' && data?.next_conversation_id) {
        e.preventDefault();
        navigateSibling(data.next_conversation_id);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [data?.next_conversation_id, data?.prev_conversation_id, navigateSibling]);

  const effectiveJobId = jobId ?? data?.job_id ?? null;
  const effectiveClusterId = clusterId ?? data?.cluster?.cluster_id ?? null;

  useEffect(() => {
    if (typeof window === 'undefined' || !effectiveJobId || !effectiveClusterId) {
      setSavedBackHref(null);
      return;
    }
    try {
      const raw = window.sessionStorage.getItem(
        `jw:cluster-return:${effectiveJobId}:${effectiveClusterId}`,
      );
      if (raw) {
        const parsed = JSON.parse(raw) as { href?: string };
        if (parsed.href && parsed.href.startsWith('/jobs/')) {
          setSavedBackHref(parsed.href);
          return;
        }
      }
    } catch {
      // 忽略损坏的 sessionStorage
    }
    setSavedBackHref(null);
  }, [effectiveClusterId, effectiveJobId]);

  const handleCopyTranscript = async () => {
    if (!data) return;
    const text = data.messages
      .map((m) => `[第 ${m.turn} 轮 · ${m.role}] ${m.content}`)
      .join('\n\n');
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // 忽略剪贴板权限拒绝
    }
  };

  if (loading && !data) {
    return (
      <div className="mx-auto max-w-content-max px-8 py-8">
        <div className="h-14 border-b border-line" />
        <div className="mt-8 grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,680px)_320px]">
          <div className="space-y-6">
            <div className="h-16 rounded-sm bg-surface-sunken" />
            <div className="h-16 rounded-sm bg-surface-sunken" />
            <div className="h-16 rounded-sm bg-surface-sunken" />
          </div>
          <div className="h-64 rounded-md border border-line bg-surface" />
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="mx-auto max-w-content-max px-8 py-8">
        <div className="max-w-reading-col rounded-md border border-danger bg-danger-wash p-6 text-sm text-danger">
          <h1 className="font-display text-lg font-semi">会话原文没能加载</h1>
          <p className="mt-1">{error ?? '未知错误'}</p>
          <div className="mt-4 flex items-center gap-3">
            <button
              type="button"
              onClick={() => void loadDetail()}
              className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              重试
            </button>
            <Link href="/" className="text-xs font-medium text-ink underline">
              返回工作台
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const backClusterHref =
    savedBackHref ??
    (effectiveJobId && data.cluster
      ? `/jobs/${encodeURIComponent(effectiveJobId)}/clusters/${encodeURIComponent(data.cluster.cluster_id)}`
      : effectiveJobId
        ? `/jobs/${encodeURIComponent(effectiveJobId)}/map`
        : '/');

  const label = data.label;

  return (
    <div className="min-h-full">
      {/* 56px 上下文条（04 §4.7） */}
      <header className="sticky top-0 z-10 border-b border-line bg-paper">
        <div className="mx-auto flex h-contextbar-h max-w-content-max items-center justify-between gap-4 px-8">
          <div className="flex min-w-0 items-center gap-3">
            <Link
              href={backClusterHref}
              className="inline-flex shrink-0 items-center gap-1.5 text-sm text-ink-muted transition-colors hover:text-ink"
            >
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              <span>{data.cluster ? data.cluster.label : '返回工作台'}</span>
            </Link>
            <span className="h-4 w-px bg-line" aria-hidden="true" />
            <span className="truncate font-mono text-xs text-ink-muted">
              会话 {data.source_id}
            </span>
            {data.truncated ? (
              <span className="rounded-xs bg-warn-wash px-1.5 py-0.5 text-2xs text-warn-text">
                超长已截断（首2+末3轮送检）
              </span>
            ) : null}
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => void handleCopyTranscript()}
              className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
                  已复制原文
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  复制原文
                </>
              )}
            </button>

            <button
              type="button"
              disabled={!data.prev_conversation_id}
              aria-disabled={!data.prev_conversation_id}
              onClick={() => navigateSibling(data.prev_conversation_id)}
              title="上一条（↑）"
              className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-2.5 text-xs text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
            >
              上一条
            </button>
            <button
              type="button"
              disabled={!data.next_conversation_id}
              aria-disabled={!data.next_conversation_id}
              onClick={() => navigateSibling(data.next_conversation_id)}
              title="下一条（↓）"
              className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-2.5 text-xs text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
            >
              下一条
            </button>
          </div>
        </div>
      </header>

      <div className="mx-auto grid max-w-content-max grid-cols-1 items-start gap-10 px-8 py-8 lg:grid-cols-[minmax(0,680px)_320px]">
        {/* 左栏 680px 文档流正文（严禁气泡：用户左 2px line 竖线，助手左缩进 32px，16/28 衬线） */}
        <article className="space-y-8">
          {data.messages.length === 0 ? (
            <div className="rounded-md border border-line bg-surface p-6 text-sm text-ink-muted">
              当前会话没有可展示的消息轮次。
            </div>
          ) : (
            data.messages.map((msg) => {
              const isUser = msg.role === 'user';
              const matchEvidence =
                label?.evidence_valid && label.evidence_message_id === msg.id;

              return (
                <section key={msg.id} className={isUser ? '' : 'pl-8'}>
                  <div className="mb-2 font-mono text-xs text-ink-muted tabular-nums">
                    第 {msg.turn} 轮 · {isUser ? '用户' : msg.role === 'assistant' ? '助手' : msg.role} ·{' '}
                    {formatDateTime(msg.created_at)}
                  </div>

                  <div
                    className={
                      isUser
                        ? 'border-l-2 border-line pl-4 font-display text-md text-ink whitespace-pre-wrap'
                        : 'font-display text-md text-ink whitespace-pre-wrap'
                    }
                  >
                    <HighlightedText
                      text={msg.content}
                      highlightStart={matchEvidence ? label?.evidence_start : null}
                      highlightEnd={matchEvidence ? label?.evidence_end : null}
                      markerIndex="①"
                      redactionRules={data.redactions}
                    />
                  </div>
                </section>
              );
            })
          )}
        </article>

        {/* sticky 320px 右栏：打标结论 + 证据引用 + 所属簇 */}
        <aside className="sticky top-20 space-y-5">
          {label ? (
            <div className="rounded-md border border-line bg-surface p-5 space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-ink-muted">打标结论</span>
                <StatusBadge variant={outcomeVariant(label.outcome)}>{label.outcome}</StatusBadge>
              </div>

              <dl className="space-y-3 text-sm">
                <div>
                  <dt className="text-xs text-ink-muted">任务摘要</dt>
                  <dd className="mt-0.5 font-medium text-ink">{label.task_summary}</dd>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <dt className="text-xs text-ink-muted">领域</dt>
                    <dd className="mt-0.5 text-ink">{label.domain}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-ink-muted">置信度</dt>
                    <dd className="mt-0.5 text-ink tabular-nums">{label.confidence.toFixed(2)}</dd>
                  </div>
                </div>
                {label.failure_types.length > 0 ? (
                  <div>
                    <dt className="text-xs text-ink-muted">失败类型</dt>
                    <dd className="mt-1 flex flex-wrap gap-1.5">
                      {label.failure_types.map((ft) => (
                        <span
                          key={ft}
                          className="rounded-xs border border-line bg-surface-sunken px-2 py-0.5 text-xs text-ink"
                        >
                          {FAILURE_TYPE_LABELS[ft] ?? ft}
                        </span>
                      ))}
                    </dd>
                  </div>
                ) : null}
                {label.signals.length > 0 ? (
                  <div>
                    <dt className="text-xs text-ink-muted">不满信号</dt>
                    <dd className="mt-1 flex flex-wrap gap-1.5">
                      {label.signals.map((sig) => (
                        <span
                          key={sig}
                          className="rounded-xs bg-warn-wash px-2 py-0.5 text-xs text-warn-text"
                        >
                          {sig}
                        </span>
                      ))}
                    </dd>
                  </div>
                ) : null}
              </dl>

              <div className="border-t border-line pt-4 space-y-1.5">
                <div className="text-xs font-medium text-ink-muted">证据引用</div>
                {label.evidence ? (
                  <p className="rounded-sm bg-accent-wash px-3 py-2 text-xs text-ink leading-relaxed">
                    <span className="mr-1 font-mono text-accent">①</span>「{label.evidence}」
                  </p>
                ) : (
                  <p className="text-xs text-ink-muted">无额外证据摘录。</p>
                )}
                {label.evidence && !label.evidence_valid ? (
                  <p className="text-2xs text-warn-text">
                    未在脱敏原文中定位到逐字一致的偏移区间，仅作参考。
                  </p>
                ) : null}
              </div>
            </div>
          ) : null}

          {data.cluster && effectiveJobId ? (
            <div className="rounded-md border border-line bg-surface p-5 space-y-2.5">
              <div className="text-xs font-medium text-ink-muted">所属意图簇</div>
              <div className="text-sm font-medium text-ink">{data.cluster.label}</div>
              <div className="text-xs text-ink-muted tabular-nums">
                {data.cluster.parent_label ? `${data.cluster.parent_label} · ` : ''}
                {data.cluster.size} 条 · 失败率 {(data.cluster.failure_rate * 100).toFixed(1)}%
              </div>
              <Link
                href={`/jobs/${encodeURIComponent(effectiveJobId)}/clusters/${encodeURIComponent(data.cluster.cluster_id)}`}
                className="inline-flex items-center gap-1 pt-1 text-xs font-medium text-accent hover:underline"
              >
                查看这簇全部会话
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
          ) : null}
        </aside>
      </div>
    </div>
  );
}

export default function ConversationDetailPage() {
  return (
    <Suspense fallback={<div className="mx-auto max-w-content-max px-8 py-8"><div className="h-64 rounded-sm bg-surface-sunken" /></div>}>
      <ConversationDetailContent />
    </Suspense>
  );
}
