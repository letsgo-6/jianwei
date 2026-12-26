'use client';

import { Check, ChevronDown, ChevronRight, ExternalLink, Minus, Pencil, Plus, Trash2, X } from 'lucide-react';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';

import { StatusBadge } from '@/components/primitives/status-badge';
import type { EvalCaseRead, EvalRubricPayload } from '@/lib/api/evalcases';

export const REJECT_REASONS = [
  '问题过于宽泛，缺乏可测焦点',
  '前序上下文不足以复现原问题',
  '来源会话实际未构成模型错误',
  '判定标准（Rubric）与业务口径不符',
] as const;

interface EvalCasePaneProps {
  evalCase: EvalCaseRead;
  index: number;
  total: number;
  editing: boolean;
  rejectOpen: boolean;
  submitting: boolean;
  readOnly?: boolean;
  onConfirmAndNext: () => void;
  onStartEdit: () => void;
  onCancelEdit: () => void;
  onSaveEdit: (rubric: EvalRubricPayload) => Promise<void>;
  onToggleReject: (open: boolean) => void;
  onSubmitReject: (reason: string) => Promise<void>;
}

function renderStatusBadge(status: EvalCaseRead['status'], edited: boolean) {
  if (status === 'confirmed') {
    return (
      <StatusBadge variant="success" dot>
        {edited ? '已编辑确认' : '已确认'}
      </StatusBadge>
    );
  }
  if (status === 'rejected') {
    return (
      <StatusBadge variant="danger" dot>
        已驳回
      </StatusBadge>
    );
  }
  return (
    <StatusBadge variant="neutral" dot>
      待审核
    </StatusBadge>
  );
}

/**
 * 单条评测用例审核面板（04_设计规格_见微.md §4.9 与 §7.2）。
 * 视觉焦点为「必须做到」判定列表；支持一键确认、内联 Rubric 编辑、四选一 Popover 驳回与原文追溯。
 */
export function EvalCasePane({
  evalCase,
  index,
  total,
  editing,
  rejectOpen,
  submitting,
  readOnly = false,
  onConfirmAndNext,
  onStartEdit,
  onCancelEdit,
  onSaveEdit,
  onToggleReject,
  onSubmitReject,
}: EvalCasePaneProps) {
  const [mustDraft, setMustDraft] = useState<string[]>(evalCase.rubric.must);
  const [mustNotDraft, setMustNotDraft] = useState<string[]>(evalCase.rubric.must_not);
  const [editError, setEditError] = useState<string | null>(null);
  const [dupsExpanded, setDupsExpanded] = useState(false);

  const firstInputRef = useRef<HTMLInputElement | null>(null);
  const rejectContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!rejectOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (
        rejectContainerRef.current &&
        e.target instanceof Node &&
        !rejectContainerRef.current.contains(e.target)
      ) {
        onToggleReject(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, [onToggleReject, rejectOpen]);

  useEffect(() => {
    setMustDraft(evalCase.rubric.must);
    setMustNotDraft(evalCase.rubric.must_not);
    setEditError(null);
    setDupsExpanded(false);
  }, [evalCase.id, evalCase.rubric]);

  useEffect(() => {
    if (editing) {
      setTimeout(() => firstInputRef.current?.focus(), 0);
    }
  }, [editing]);

  const handleSave = async () => {
    const cleanMust = mustDraft.map((s) => s.trim()).filter(Boolean);
    const cleanMustNot = mustNotDraft.map((s) => s.trim()).filter(Boolean);
    if (cleanMust.length === 0) {
      setEditError('「必须做到」至少保留一条有效判定标准');
      return;
    }
    setEditError(null);
    await onSaveEdit({ must: cleanMust, must_not: cleanMustNot });
  };

  return (
    <div className="mx-auto max-w-[816px] space-y-6 pb-8">
      {/* 顶栏：用例序位、元数据、主确认按钮与驳回 Popover */}
      <header className="relative flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="font-mono text-sm font-medium text-ink tabular-nums">
            用例 {index + 1} / {total}
          </span>
          {renderStatusBadge(evalCase.status, evalCase.edited)}
          <StatusBadge variant="neutral">{evalCase.failure_type}</StatusBadge>
          <span className="rounded-xs bg-surface-sunken px-2 py-0.5 text-xs text-ink-muted">
            {evalCase.cluster_label}
          </span>
          <Link
            href={`/conversations/${encodeURIComponent(evalCase.source_conversation_id)}?job_id=${encodeURIComponent(evalCase.job_id)}&cluster_id=${encodeURIComponent(evalCase.cluster_id ?? '')}&from=evals`}
            className="inline-flex items-center gap-1 font-mono text-xs text-accent hover:text-accent-hover"
          >
            <span>来源 {evalCase.source_id}</span>
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </Link>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {readOnly ? (
            <span className="text-[13px] text-ink-muted">示例报告不支持此操作</span>
          ) : (
            <>
              {!editing ? (
                <button
                  type="button"
                  disabled={submitting}
                  aria-disabled={submitting}
                  onClick={onStartEdit}
                  className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                  编辑 <kbd className="font-mono text-[11px] text-ink-muted">E</kbd>
                </button>
              ) : null}

              <div className="relative" ref={rejectContainerRef}>
                <button
                  type="button"
                  disabled={submitting}
                  aria-disabled={submitting}
                  onClick={() => onToggleReject(!rejectOpen)}
                  className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:border-danger hover:text-danger disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                  驳回 <kbd className="font-mono text-[11px] text-ink-muted">X</kbd>
                </button>

                {rejectOpen ? (
                  <div
                    role="dialog"
                    aria-label="选择驳回原因"
                    className="absolute right-0 top-10 z-popover w-[260px] rounded-sm border border-line-strong bg-surface p-2 shadow-popover"
                  >
                    <div className="px-2 py-1 text-xs font-medium text-ink-muted">
                      选择驳回原因（按 1–4 直选）
                    </div>
                    <div className="mt-1 space-y-1">
                      {REJECT_REASONS.map((reason, idx) => (
                        <button
                          key={reason}
                          type="button"
                          disabled={submitting}
                          onClick={() => void onSubmitReject(reason)}
                          className="flex w-full items-start gap-2 rounded-xs px-2 py-1.5 text-left text-xs text-ink hover:bg-danger-wash hover:text-danger"
                        >
                          <span className="font-mono text-[11px] text-ink-muted">{idx + 1}.</span>
                          <span>{reason}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>

              <button
                type="button"
                data-autofocus="true"
                disabled={submitting}
                aria-disabled={submitting}
                onClick={onConfirmAndNext}
                className="inline-flex h-8 items-center gap-1.5 rounded-sm bg-accent px-3.5 text-xs font-medium text-ink-inverse hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
                确认并下一条 <kbd className="font-mono text-[11px]">↵</kbd>
              </button>
            </>
          )}
        </div>
      </header>

      {evalCase.status === 'rejected' && evalCase.reject_reason ? (
        <div className="rounded-sm border border-danger/30 bg-danger-wash px-4 py-2.5 text-xs text-danger">
          已驳回原因：{evalCase.reject_reason}
        </div>
      ) : null}

      {/* 输入与前置用户上下文（严格不含助手轮） */}
      <section className="space-y-4">
        <div>
          <h2 className="text-xs font-medium text-ink-muted">输入（用户待评测问题）</h2>
          <p className="mt-1.5 font-display text-base leading-7 text-ink">{evalCase.input}</p>
        </div>

        <div>
          <h2 className="text-xs font-medium text-ink-muted">
            前置上下文（仅保留证据前用户轮，最多 3 轮）
          </h2>
          {evalCase.context.length === 0 ? (
            <p className="mt-1 text-sm text-ink-muted">无前序上下文（单轮提问）</p>
          ) : (
            <ul className="mt-1.5 space-y-1.5 border-l-2 border-line pl-3 text-sm text-ink-muted">
              {evalCase.context.map((ctx, idx) => (
                <li key={`${evalCase.id}-ctx-${idx}`}>
                  <span className="mr-1.5 font-mono text-xs text-ink-disabled">
                    第{ctx.turn}轮
                  </span>
                  <span>{ctx.content}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      {/* 视觉焦点：行为判定 Rubric（必须做到 + 不得做到） */}
      <section className="space-y-5 border-t border-line pt-5">
        <div>
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semi text-ink">必须做到</h2>
            {editing ? (
              <button
                type="button"
                onClick={() => setMustDraft((prev) => [...prev, ''])}
                className="inline-flex items-center gap-1 text-xs text-accent hover:underline"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                添加一条
              </button>
            ) : null}
          </div>

          {editing ? (
            <div className="mt-2.5 space-y-2">
              {mustDraft.map((item, idx) => (
                <div key={`edit-must-${idx}`} className="flex items-center gap-2">
                  <Check className="h-4 w-4 shrink-0 text-success" aria-hidden="true" />
                  <input
                    ref={idx === 0 ? firstInputRef : null}
                    type="text"
                    value={item}
                    onChange={(e) =>
                      setMustDraft((prev) => prev.map((v, i) => (i === idx ? e.target.value : v)))
                    }
                    className="h-8 flex-1 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                  />
                  {mustDraft.length > 1 ? (
                    <button
                      type="button"
                      onClick={() => setMustDraft((prev) => prev.filter((_, i) => i !== idx))}
                      className="inline-flex h-8 w-8 items-center justify-center rounded-sm text-ink-muted hover:text-danger"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <ul className="mt-2 divide-y divide-line rounded-sm border border-line bg-surface">
              {evalCase.rubric.must.map((rule, idx) => (
                <li
                  key={`${evalCase.id}-must-${idx}`}
                  className="flex min-h-[38px] items-center gap-2.5 px-3.5 py-2 text-sm text-ink"
                >
                  <Check className="h-4 w-4 shrink-0 text-success" aria-hidden="true" />
                  <span>{rule}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div>
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semi text-ink">不得做到</h2>
            {editing ? (
              <button
                type="button"
                onClick={() => setMustNotDraft((prev) => [...prev, ''])}
                className="inline-flex items-center gap-1 text-xs text-accent hover:underline"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                添加一条
              </button>
            ) : null}
          </div>

          {editing ? (
            <div className="mt-2.5 space-y-2">
              {mustNotDraft.map((item, idx) => (
                <div key={`edit-mustnot-${idx}`} className="flex items-center gap-2">
                  <Minus className="h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
                  <input
                    type="text"
                    value={item}
                    onChange={(e) =>
                      setMustNotDraft((prev) =>
                        prev.map((v, i) => (i === idx ? e.target.value : v)),
                      )
                    }
                    className="h-8 flex-1 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                  />
                  <button
                    type="button"
                    onClick={() => setMustNotDraft((prev) => prev.filter((_, i) => i !== idx))}
                    className="inline-flex h-8 w-8 items-center justify-center rounded-sm text-ink-muted hover:text-danger"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              ))}
            </div>
          ) : evalCase.rubric.must_not.length > 0 ? (
            <ul className="mt-2 divide-y divide-line rounded-sm border border-line bg-surface">
              {evalCase.rubric.must_not.map((rule, idx) => (
                <li
                  key={`${evalCase.id}-mustnot-${idx}`}
                  className="flex min-h-[38px] items-center gap-2.5 px-3.5 py-2 text-sm text-ink"
                >
                  <Minus className="h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
                  <span>{rule}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1.5 text-xs text-ink-muted">未配置额外禁止项</p>
          )}
        </div>

        {editing ? (
          <div className="space-y-2 pt-1">
            {editError ? <p className="text-xs text-danger">{editError}</p> : null}
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={submitting}
                aria-disabled={submitting}
                onClick={() => void handleSave()}
                className="inline-flex h-8 items-center rounded-sm bg-accent px-3.5 text-xs font-medium text-ink-inverse hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
              >
                保存 Rubric 并确认
              </button>
              <button
                type="button"
                onClick={onCancelEdit}
                className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs text-ink-muted hover:text-ink"
              >
                取消 (Esc)
              </button>
            </div>
          </div>
        ) : null}
      </section>

      {/* 簇内 cosine > 0.9 去重折叠展区 */}
      {evalCase.duplicate_count > 0 ? (
        <section className="border-t border-line pt-4">
          <button
            type="button"
            onClick={() => setDupsExpanded((prev) => !prev)}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink"
          >
            {dupsExpanded ? (
              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>同簇相似问法已合并（{evalCase.duplicate_count} 条）</span>
          </button>

          {dupsExpanded ? (
            <ul className="mt-2.5 space-y-2 rounded-sm border border-line bg-surface-sunken p-3">
              {evalCase.duplicates.map((dup) => (
                <li
                  key={dup.id}
                  className="flex flex-wrap items-baseline justify-between gap-2 text-xs"
                >
                  <span className="text-ink">{dup.input}</span>
                  <Link
                    href={`/conversations/${encodeURIComponent(dup.source_conversation_id)}?job_id=${encodeURIComponent(evalCase.job_id)}&cluster_id=${encodeURIComponent(evalCase.cluster_id ?? '')}&from=evals`}
                    className="font-mono text-accent hover:underline"
                  >
                    {dup.source_id}
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
