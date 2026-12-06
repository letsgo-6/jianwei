import { Check } from 'lucide-react';
import type { ImportStep } from '@/lib/stores/import-store';

interface VerticalStepperProps {
  currentStep: ImportStep;
  onSelectStep?: (step: ImportStep) => void;
  maxReachedStep: ImportStep;
}

const STEPS: { step: ImportStep; title: string; subtitle: string }[] = [
  { step: 1, title: '上传', subtitle: '选择 CSV / JSON / JSONL' },
  { step: 2, title: '字段映射', subtitle: '识别会话与角色结构' },
  { step: 3, title: '脱敏预览', subtitle: '确认入库前隐私规则' },
  { step: 4, title: '采样配置', subtitle: '全量或随机抽样入库' },
];

/** 导入向导左侧 240px 粘性步进器（04 §4.2）。 */
export function VerticalStepper({
  currentStep,
  onSelectStep,
  maxReachedStep,
}: VerticalStepperProps) {
  const remaining = 4 - currentStep;

  return (
    <aside className="sticky top-8 self-start">
      <ol className="space-y-1">
        {STEPS.map((item, idx) => {
          const isDone = item.step < currentStep;
          const isCurrent = item.step === currentStep;
          const clickable = Boolean(onSelectStep && item.step <= maxReachedStep && item.step !== currentStep);

          return (
            <li key={item.step} className="relative pb-6 last:pb-0">
              {idx < STEPS.length - 1 ? (
                <span
                  aria-hidden="true"
                  className={`absolute left-[11px] top-7 bottom-1 w-px ${
                    isDone ? 'bg-accent' : 'bg-line'
                  }`}
                />
              ) : null}
              <button
                type="button"
                disabled={!clickable}
                aria-disabled={!clickable}
                aria-current={isCurrent ? 'step' : undefined}
                onClick={() => clickable && onSelectStep?.(item.step)}
                className={`flex w-full items-start gap-3 text-left ${
                  clickable ? 'cursor-pointer' : 'cursor-default'
                }`}
              >
                <span
                  className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-medium tabular-nums transition-colors duration-fast ${
                    isDone
                      ? 'bg-accent text-ink-inverse'
                      : isCurrent
                        ? 'border border-accent bg-surface-selected text-accent'
                        : 'border border-line-strong bg-surface text-ink-muted'
                  }`}
                >
                  {isDone ? <Check className="h-3.5 w-3.5" strokeWidth={2.2} /> : item.step}
                </span>
                <span className="min-w-0 pt-0.5">
                  <span
                    className={`block text-base ${
                      isCurrent ? 'font-medium text-ink' : 'text-ink-muted'
                    }`}
                  >
                    {item.title}
                  </span>
                  <span className="mt-0.5 block text-xs text-ink-muted">
                    {isDone ? '已完成' : isCurrent ? '当前' : item.subtitle}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>

      <div className="mt-8 border-t border-line pt-4 text-xs text-ink-muted tabular-nums">
        {remaining === 0 ? '最后一步' : `还差 ${remaining} 步`}
      </div>
    </aside>
  );
}
