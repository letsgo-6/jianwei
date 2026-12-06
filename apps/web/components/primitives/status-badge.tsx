import type { ReactNode } from 'react';

export type BadgeVariant = 'neutral' | 'success' | 'warn' | 'danger' | 'accent' | 'judgment';

interface StatusBadgeProps {
  variant?: BadgeVariant;
  size?: 'xs' | 'sm';
  dot?: boolean;
  children: ReactNode;
}

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: 'bg-neutral-badge text-ink-muted',
  success: 'bg-success-wash text-success',
  warn: 'bg-warn-wash text-warn-text',
  danger: 'bg-danger-wash text-danger',
  accent: 'bg-accent-wash text-accent',
  judgment: 'border border-judgment-line bg-judgment-wash text-judgment',
};

/** 遵循 04_设计规格_见微.md §5.5 的状态徽标（2px 圆角，仅 judgment 带描边）。 */
export function StatusBadge({
  variant = 'neutral',
  size = 'xs',
  dot = false,
  children,
}: StatusBadgeProps) {
  const heightCls = size === 'sm' ? 'h-6' : 'h-5';
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-xs px-2 text-xs font-medium ${heightCls} ${VARIANT_CLASSES[variant]}`}
    >
      {dot ? <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" /> : null}
      {children}
    </span>
  );
}
