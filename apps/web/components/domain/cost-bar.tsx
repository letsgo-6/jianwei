'use client';

interface CostBarProps {
  spent: number;
  cap: number;
  estimated?: number;
  currency?: string;
}

/** 费用与预算进度条（遵循 04_设计规格_见微.md：<70% 钴蓝，70–90% 琥珀，>=90% 砖红预警）。 */
export function CostBar({ spent, cap, estimated, currency = 'CNY' }: CostBarProps) {
  const safeCap = cap > 0 ? cap : 1;
  const ratio = Math.max(0, spent / safeCap);
  const pct = Math.min(100, Math.round(ratio * 100));
  const symbol = currency === 'CNY' ? '¥' : `${currency} `;

  let barCls = 'bg-accent';
  if (ratio >= 0.9) {
    barCls = 'bg-danger';
  } else if (ratio >= 0.7) {
    barCls = 'bg-warn';
  }

  return (
    <div className="space-y-2.5">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <div>
          <span className="text-ink-muted">已花</span>{' '}
          <span className="font-semi text-ink tabular-nums">
            {symbol}
            {spent.toFixed(2)}
          </span>
        </div>
        <div className="text-ink-muted tabular-nums">
          上限 {symbol}
          {cap.toFixed(2)}
        </div>
      </div>

      <div
        className="h-2 w-full overflow-hidden rounded-xs bg-surface-sunken"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={`h-full transition-all duration-300 ${barCls}`}
          style={{ width: `${pct}%` }}
        />
      </div>

      <div className="flex items-center justify-between gap-2 text-xs text-ink-muted tabular-nums">
        <span>已消耗 {Math.round(ratio * 100)}%</span>
        {estimated != null && estimated > 0 ? (
          <span>
            预估总计 {symbol}
            {estimated.toFixed(2)}
          </span>
        ) : null}
      </div>

      {ratio >= 0.9 ? (
        <p className="rounded-xs bg-danger-wash px-2.5 py-1.5 text-xs text-danger">
          {ratio >= 1
            ? '已达到或超出预算上限，系统已触发预算保护暂停。'
            : '已接近预算上限（≥ 90%），超额时将自动暂停并保留已完成结果。'}
        </p>
      ) : null}
    </div>
  );
}
