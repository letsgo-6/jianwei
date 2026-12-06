interface PiiSpanProps {
  placeholder: string;
  hint?: string;
}

/** 行内脱敏占位标签（04_设计规格_见微.md §4.7：sunken 底 + 1px line 描边 + 2px 圆角）。 */
export function PiiSpan({ placeholder, hint }: PiiSpanProps) {
  return (
    <span
      title={hint ?? `已替换：${placeholder}`}
      className="mx-0.5 inline-block rounded-xs border border-line bg-surface-sunken px-1 font-mono text-[0.92em] text-ink-muted"
    >
      {placeholder}
    </span>
  );
}
