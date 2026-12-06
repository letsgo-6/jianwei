'use client';

import { AlertCircle, Check, Circle, Loader2, PauseCircle } from 'lucide-react';

import type { JobStageRead } from '../../lib/api/jobs';

interface StageTimelineProps {
  stages: JobStageRead[];
}

function renderStageIcon(status: string) {
  switch (status) {
    case 'succeeded':
      return <Check className="h-4 w-4 text-success" aria-hidden="true" />;
    case 'running':
      return <Loader2 className="h-4 w-4 animate-spin text-accent" aria-hidden="true" />;
    case 'paused':
      return <PauseCircle className="h-4 w-4 text-warn-text" aria-hidden="true" />;
    case 'failed':
      return <AlertCircle className="h-4 w-4 text-danger" aria-hidden="true" />;
    default:
      return <Circle className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />;
  }
}

function stageStatusHint(stage: JobStageRead): string {
  if (stage.status === 'succeeded') {
    if (stage.total > 0) {
      return stage.failed > 0
        ? `已完成 ${stage.done - stage.failed} / ${stage.total}（${stage.failed} 条异常已跳过）`
        : `已完成 ${stage.done} / ${stage.total}`;
    }
    return '已完成';
  }
  if (stage.status === 'running') {
    return stage.total > 0 ? `${stage.done} / ${stage.total}` : '处理中';
  }
  if (stage.status === 'paused') {
    return stage.total > 0 ? `已暂停（${stage.done} / ${stage.total}）` : '已暂停';
  }
  if (stage.status === 'failed') {
    return stage.last_error || '执行失败';
  }
  if (stage.status === 'skipped') {
    return '已跳过';
  }
  return '等待中';
}

/** 7 阶段流水线时间线（每行 48px，仅当前 running 阶段展示 4px 细进度条）。 */
export function StageTimeline({ stages }: StageTimelineProps) {
  return (
    <ol className="divide-y divide-line rounded-md border border-line bg-surface">
      {stages.map((stage, index) => {
        const isActive = stage.status === 'running';
        const pct =
          stage.total > 0 ? Math.min(100, Math.round((stage.done / stage.total) * 100)) : 0;

        return (
          <li key={stage.stage_key} className="min-h-12 px-4 py-3">
            <div className="flex items-center justify-between gap-4">
              <div className="flex min-w-0 items-center gap-3">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center">
                  {renderStageIcon(stage.status)}
                </span>
                <span className="text-xs text-ink-muted tabular-nums">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span
                  className={`truncate text-sm ${
                    isActive
                      ? 'font-semi text-ink'
                      : stage.status === 'skipped'
                        ? 'text-ink-muted'
                        : 'font-medium text-ink'
                  }`}
                >
                  {stage.label}
                </span>
              </div>

              <div className="shrink-0 text-right text-xs text-ink-muted tabular-nums">
                {stageStatusHint(stage)}
              </div>
            </div>

            {isActive ? (
              <div className="mt-2.5 pl-8">
                <div className="h-1 w-full overflow-hidden rounded-xs bg-surface-sunken">
                  <div
                    className="h-full bg-accent transition-all duration-300"
                    style={{ width: `${pct}%` }}
                  />
                </div>
                {stage.failed > 0 ? (
                  <p className="mt-1 text-xs text-warn-text tabular-nums">
                    已有 {stage.failed} 条坏行/解析异常被隔离，其余继续处理
                  </p>
                ) : null}
              </div>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}
