import { ArrowRight, Check } from 'lucide-react';

interface MapFieldRowProps {
  id: string;
  targetLabel: string;
  required?: boolean;
  value: string;
  options: string[];
  autoDetected: boolean;
  onChange: (nextValue: string) => void;
}

/** 导入第 2 步字段映射行（04_设计规格_见微.md §5.8）。 */
export function MapFieldRow({
  id,
  targetLabel,
  required = false,
  value,
  options,
  autoDetected,
  onChange,
}: MapFieldRowProps) {
  const needsManual = required && !value;
  const selectId = `map-field-${id}`;
  const hintId = `map-hint-${id}`;

  return (
    <div
      className={`flex h-[52px] items-center justify-between border-b border-line px-4 last:border-b-0 ${
        needsManual ? 'bg-warn-wash' : 'bg-surface'
      }`}
    >
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <label
          htmlFor={selectId}
          className={`text-sm ${needsManual ? 'font-semi text-ink' : 'text-ink'}`}
        >
          {targetLabel}
        </label>
        {required ? (
          <span className="text-2xs text-ink-muted">必选</span>
        ) : (
          <span className="text-2xs text-ink-muted">可选</span>
        )}
      </div>

      <div className="flex w-8 shrink-0 items-center justify-center text-ink-muted" aria-hidden="true">
        <ArrowRight className="h-3.5 w-3.5" />
      </div>

      <div className="flex min-w-0 flex-1 items-center gap-3">
        <select
          id={selectId}
          value={value}
          aria-invalid={needsManual}
          aria-describedby={hintId}
          onChange={(e) => onChange(e.target.value)}
          className={`h-8 w-full max-w-[220px] rounded-sm border bg-surface px-2.5 text-sm text-ink transition-colors duration-fast focus:outline-none ${
            needsManual ? 'border-warn' : 'border-line-strong'
          }`}
        >
          <option value="">{required ? '请选择字段' : '不映射'}</option>
          {options.map((field) => (
            <option key={field} value={field}>
              {field}
            </option>
          ))}
        </select>

        <span id={hintId} className="flex shrink-0 items-center gap-1 text-xs">
          {needsManual ? (
            <span className="text-warn-text">需手动指定</span>
          ) : value && autoDetected ? (
            <>
              <Check className="h-3 w-3 text-success" strokeWidth={2.2} />
              <span className="text-ink-muted">已自动识别</span>
            </>
          ) : value ? (
            <span className="text-ink-muted">已选择</span>
          ) : (
            <span className="text-ink-muted">未映射</span>
          )}
        </span>
      </div>
    </div>
  );
}
