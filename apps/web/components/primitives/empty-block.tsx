import type { ReactNode } from 'react';

interface EmptyBlockProps {
  title: string;
  description: string;
  action?: ReactNode;
  inChart?: boolean;
}

/** 规范空态块：衬线标题 + 说明 + 行动按钮；无插画、无 emoji、禁用「暂无数据」。 */
export function EmptyBlock({ title, description, action, inChart = false }: EmptyBlockProps) {
  return (
    <div
      className={`flex min-h-[200px] w-full items-center justify-center rounded-sm px-6 py-10 ${
        inChart ? 'bg-surface-sunken' : 'bg-transparent'
      }`}
    >
      <div className="max-w-[420px] text-center">
        <h2 className="font-display text-lg font-medium text-ink">{title}</h2>
        <p className="mt-2 text-base text-ink-muted">{description}</p>
        {action ? <div className="mt-6 flex justify-center gap-3">{action}</div> : null}
      </div>
    </div>
  );
}
