import { Fragment } from 'react';
import { PiiSpan } from '@/components/domain/pii-span';
import type { RedactionDiffMessage, RedactionRuleHit } from '@/lib/api/datasets';
import { formatNumber } from '@/lib/format';

interface DesensitizeDiffProps {
  items: RedactionDiffMessage[];
  stats: RedactionRuleHit[];
  scannedConversations: number;
  totalHits: number;
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function renderRedactedText(text: string, stats: RedactionRuleHit[]) {
  const hitInfoByPlaceholder = new Map<string, RedactionRuleHit>();
  for (const s of stats) {
    if (s.placeholder) {
      hitInfoByPlaceholder.set(s.placeholder, s);
    }
  }
  const placeholders = Array.from(hitInfoByPlaceholder.keys()).sort((a, b) => b.length - a.length);
  if (placeholders.length === 0) {
    return text;
  }

  const pattern = new RegExp(`(${placeholders.map(escapeRegExp).join('|')})`, 'g');
  const parts = text.split(pattern);
  return parts.map((part, idx) => {
    const info = hitInfoByPlaceholder.get(part);
    if (info) {
      return (
        <PiiSpan
          key={`${idx}-${part}`}
          placeholder={part}
          hint={`已替换：${info.name}（命中 ${formatNumber(info.hit_count)} 次）`}
        />
      );
    }
    return <Fragment key={`${idx}-${part}`}>{part}</Fragment>;
  });
}

/** 原文与脱敏后左右对照 + 规则命中统计卡片（04 §4.2 / §10.2）。 */
export function DesensitizeDiff({
  items,
  stats,
  scannedConversations,
  totalHits,
}: DesensitizeDiffProps) {
  return (
    <div className="space-y-4">
      {/* 汇总统计条 */}
      <div className="rounded-md border border-line bg-surface px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="text-ink tabular-nums">
            样本抽检 <span className="font-semi">{formatNumber(scannedConversations)}</span>{' '}
            条会话 · 已启用规则共替换{' '}
            <span className="font-semi">{formatNumber(totalHits)}</span> 处敏感信息
          </span>
          <span className="text-xs text-ink-muted">预览实时计算，确认提交前原文不落库</span>
        </div>
        <div className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 border-t border-line pt-2.5 text-xs text-ink-muted tabular-nums">
          {stats.map((s) => (
            <span key={s.rule_id}>
              {s.name}：{formatNumber(s.hit_count)}
              {!s.enabled ? '（未开启）' : ''}
            </span>
          ))}
        </div>
      </div>

      {/* 原文 / 脱敏后 左右对照表 */}
      <div className="overflow-hidden rounded-sm border border-line bg-surface">
        <table className="w-full table-fixed border-collapse text-left">
          <thead>
            <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
              <th className="w-1/2 border-r border-line px-4 font-medium">原文（仅预览）</th>
              <th className="w-1/2 px-4 font-medium">脱敏后（入库文本）</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={2} className="px-4 py-6 text-center text-sm text-ink-muted">
                  当前样本中没有可预览的消息内容。
                </td>
              </tr>
            ) : (
              items.map((item, idx) => (
                <tr
                  key={`${item.source_id}-${item.turn}-${idx}`}
                  className="border-b border-line align-top text-sm last:border-b-0"
                >
                  <td className="border-r border-line px-4 py-3">
                    <div className="mb-1 font-mono text-2xs text-ink-muted">
                      {item.source_id} · 第 {item.turn} 轮
                    </div>
                    <div className="whitespace-pre-wrap break-words text-ink">{item.original}</div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="mb-1 font-mono text-2xs text-ink-muted">
                      {item.matched_rules.length > 0
                        ? `命中 ${item.matched_rules.length} 类规则`
                        : '未命中敏感信息'}
                    </div>
                    <div className="whitespace-pre-wrap break-words text-ink">
                      {renderRedactedText(item.redacted, stats)}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
