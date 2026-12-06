'use client';

import type { ReactNode } from 'react';

import type { OverviewRedactionRule } from '@/lib/api/insights';
import { PiiSpan } from './pii-span';

const PII_TOKEN_RE = /(\[[^\]]{1,20}\])/g;

interface HighlightedTextProps {
  text: string;
  highlightStart?: number | null;
  highlightEnd?: number | null;
  markerIndex?: string;
  redactionRules?: OverviewRedactionRule[];
}

function renderWithPiiSpans(
  segment: string,
  keyPrefix: string,
  ruleMap: Map<string, OverviewRedactionRule>,
): ReactNode[] {
  const parts = segment.split(PII_TOKEN_RE);
  return parts.map((part, idx) => {
    if (!part) return null;
    if (part.startsWith('[') && part.endsWith(']')) {
      const rule = ruleMap.get(part);
      const hint = rule
        ? `已替换：${rule.name}（累计命中 ${rule.hit_count.toLocaleString('zh-CN')} 次）`
        : `已脱敏：${part}`;
      return <PiiSpan key={`${keyPrefix}-p-${idx}`} placeholder={part} hint={hint} />;
    }
    return <span key={`${keyPrefix}-t-${idx}`}>{part}</span>;
  });
}

/** 同时渲染精确字符区间证据高亮（<mark>）与行内脱敏占位符（PiiSpan）。 */
export function HighlightedText({
  text,
  highlightStart,
  highlightEnd,
  markerIndex = '①',
  redactionRules = [],
}: HighlightedTextProps) {
  const ruleMap = new Map<string, OverviewRedactionRule>();
  for (const r of redactionRules) {
    ruleMap.set(r.placeholder, r);
  }

  const hasValidRange =
    highlightStart != null &&
    highlightEnd != null &&
    highlightStart >= 0 &&
    highlightEnd > highlightStart &&
    highlightEnd <= text.length;

  if (!hasValidRange) {
    return <>{renderWithPiiSpans(text, 'plain', ruleMap)}</>;
  }

  const before = text.slice(0, highlightStart);
  const matched = text.slice(highlightStart, highlightEnd);
  const after = text.slice(highlightEnd);

  return (
    <>
      {before ? renderWithPiiSpans(before, 'pre', ruleMap) : null}
      <mark className="rounded-xs border-b-[1.5px] border-accent-line bg-accent-wash px-0.5 text-ink">
        {renderWithPiiSpans(matched, 'mark', ruleMap)}
        <sup className="ml-0.5 font-mono text-2xs text-accent select-none">{markerIndex}</sup>
      </mark>
      {after ? renderWithPiiSpans(after, 'post', ruleMap) : null}
    </>
  );
}
