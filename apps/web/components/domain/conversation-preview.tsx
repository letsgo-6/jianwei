import type { PreviewConversation } from '@/lib/api/datasets';
import { formatDateTime, formatNumber } from '@/lib/format';

interface ConversationPreviewProps {
  items: PreviewConversation[];
}

const ROLE_LABELS: Record<string, string> = {
  user: '用户',
  assistant: '助手',
  system: '系统',
  other: '其他',
};

/** 5 条会话渲染预览（遵循 04 §4.7 左对齐文档流，无聊天气泡，保留换行与代码块）。 */
export function ConversationPreview({ items }: ConversationPreviewProps) {
  if (items.length === 0) {
    return null;
  }

  return (
    <div className="space-y-4">
      {items.map((conv, index) => (
        <article
          key={`${conv.source_id}-${index}`}
          className="rounded-md border border-line bg-surface p-5"
        >
          <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
            <div className="flex items-center gap-3">
              <span className="font-mono text-xs text-ink-muted">{conv.source_id}</span>
              <span className="text-xs text-ink-muted tabular-nums">
                {formatNumber(conv.turn_count)} 轮 · {formatNumber(conv.char_len)} 字
              </span>
            </div>
            <span className="font-mono text-2xs text-ink-muted">
              {formatDateTime(conv.started_at)}
            </span>
          </header>

          <div className="mt-4 space-y-5">
            {conv.messages.map((msg) => {
              const isUser = msg.role === 'user';
              return (
                <div
                  key={`${conv.source_id}-${msg.turn}`}
                  className={isUser ? 'border-l-2 border-line pl-4' : 'pl-8'}
                >
                  <div className="mb-1 flex items-center gap-2 text-xs text-ink-muted">
                    <span className="font-medium text-ink">
                      {ROLE_LABELS[msg.role] ?? msg.role}
                    </span>
                    <span className="font-mono text-2xs tabular-nums">第 {msg.turn} 轮</span>
                  </div>
                  <div className="whitespace-pre-wrap break-words font-display text-sm leading-relaxed text-ink">
                    {msg.content}
                  </div>
                </div>
              );
            })}
          </div>
        </article>
      ))}
    </div>
  );
}
