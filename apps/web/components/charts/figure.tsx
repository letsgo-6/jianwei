'use client';

import type { ReactNode } from 'react';

interface FigureProps {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  legend?: ReactNode;
  children: ReactNode;
}

/** 图表统一外框（04 §6.4：无描边无背景，直接坐在纸底上）。 */
export function Figure({ title, subtitle, actions, legend, children }: FigureProps) {
  return (
    <section className="space-y-2">
      <div className="flex h-12 items-center justify-between gap-4">
        <div className="flex min-w-0 items-baseline gap-2.5">
          <h3 className="truncate text-md font-medium text-ink">{title}</h3>
          {subtitle ? <span className="text-xs text-ink-muted">{subtitle}</span> : null}
        </div>
        {actions ? <div className="flex shrink-0 items-center gap-3">{actions}</div> : null}
      </div>

      <div>{children}</div>

      {legend ? <div className="min-h-6 pt-1">{legend}</div> : null}
    </section>
  );
}
