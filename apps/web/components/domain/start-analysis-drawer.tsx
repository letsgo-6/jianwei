'use client';

import { Loader2, X } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';

import type { DatasetSummary } from '@/lib/api/datasets';
import {
  createJob,
  estimateJob,
  formatDurationZh,
  type JobEstimateResponse,
} from '@/lib/api/jobs';
import { getSettings } from '@/lib/api/settings';
import { formatNumber } from '@/lib/format';

export type AnalysisTemplateKey = 'full_report' | 'failure_only' | 'eval_only' | 'custom';
export type AnalysisMaxStage = 'label' | 'name' | 'score' | 'evalgen';

export const ANALYSIS_TEMPLATES: Array<{
  key: AnalysisTemplateKey;
  title: string;
  desc: string;
  maxStage: AnalysisMaxStage;
  estimateHint: string;
}> = [
  {
    key: 'full_report',
    title: '完整报告',
    desc: '四问全覆盖（概览 + 地图 + 机会 + 评测集）',
    maxStage: 'evalgen',
    estimateHint: '含机会排序与回归出题',
  },
  {
    key: 'failure_only',
    title: '只做失败归因',
    desc: '跳过机会排序与出题，聚焦意图地图与失败热力分布',
    maxStage: 'name',
    estimateHint: '约省 22% 耗时与下游费用',
  },
  {
    key: 'eval_only',
    title: '只出回归评测集',
    desc: '跳过机会卡排序，直接从失败簇生成回归用例与 Rubric',
    maxStage: 'evalgen',
    estimateHint: '直达评测集工作台',
  },
  {
    key: 'custom',
    title: '自定义',
    desc: '手动指定流水线截止阶段与运行参数',
    maxStage: 'evalgen',
    estimateHint: '按所选阶段实时重算',
  },
];

interface StartAnalysisDrawerProps {
  open: boolean;
  onClose: () => void;
  datasets: DatasetSummary[];
  initialDatasetId?: string | null;
}

/** 复用已入库数据集二次发起分析的配置抽屉（免重传原始文件）。 */
export function StartAnalysisDrawer({
  open,
  onClose,
  datasets,
  initialDatasetId,
}: StartAnalysisDrawerProps) {
  const router = useRouter();
  const [datasetId, setDatasetId] = useState<string>('');
  const [templateKey, setTemplateKey] = useState<AnalysisTemplateKey>('full_report');
  const [maxStage, setMaxStage] = useState<AnalysisMaxStage>('evalgen');
  const [promptVersion, setPromptVersion] = useState<string>('v0.5');
  const [budgetCap, setBudgetCap] = useState<number>(60);
  const [jobName, setJobName] = useState<string>('');
  const [nameTouched, setNameTouched] = useState(false);

  const [estimate, setEstimate] = useState<JobEstimateResponse | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const readyDatasets = useMemo(
    () => datasets.filter((d) => (d.committed_conversations ?? d.row_total) > 0),
    [datasets],
  );

  const selectedDataset = useMemo(
    () => readyDatasets.find((d) => d.id === datasetId) ?? null,
    [datasetId, readyDatasets],
  );

  // 打开时初始化预选数据集与默认预算上限
  useEffect(() => {
    if (!open) return;
    setErrorMsg(null);
    setNameTouched(false);
    setTemplateKey('full_report');
    setMaxStage('evalgen');
    setPromptVersion('v0.5');

    const preferred =
      (initialDatasetId && readyDatasets.some((d) => d.id === initialDatasetId)
        ? initialDatasetId
        : null) ??
      readyDatasets.find((d) => !d.id.includes('demo'))?.id ??
      readyDatasets[0]?.id ??
      '';
    setDatasetId(preferred);

    let cancelled = false;
    void getSettings()
      .then((s) => {
        if (!cancelled && Number.isFinite(s.default_budget_cap) && s.default_budget_cap > 0) {
          setBudgetCap(s.default_budget_cap);
        }
      })
      .catch(() => {
        // 读取失败沿用默认 60 元预算上限
      });

    return () => {
      cancelled = true;
    };
  }, [initialDatasetId, open, readyDatasets]);

  // 自动同步默认任务名（除非用户手动编辑过）
  useEffect(() => {
    if (!open || nameTouched || !selectedDataset) return;
    setJobName(`${selectedDataset.name} · 意图分析（${promptVersion}）`);
  }, [nameTouched, open, promptVersion, selectedDataset]);

  // Esc 关闭
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose, open]);

  // 防抖调用 estimateJob 联动预估费用与耗时
  useEffect(() => {
    if (!open || !datasetId) {
      setEstimate(null);
      return;
    }
    let cancelled = false;
    setEstimating(true);
    setErrorMsg(null);
    const timer = window.setTimeout(async () => {
      try {
        const res = await estimateJob({
          dataset_id: datasetId,
          sample_mode: 'full',
          prompt_version: promptVersion,
          budget_cap: budgetCap,
          max_stage: maxStage,
          template: templateKey,
        });
        if (!cancelled) setEstimate(res);
      } catch (err) {
        if (!cancelled) {
          setEstimate(null);
          setErrorMsg(err instanceof Error ? err.message : '成本预估失败');
        }
      } finally {
        if (!cancelled) setEstimating(false);
      }
    }, 150);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [budgetCap, datasetId, maxStage, open, promptVersion, templateKey]);

  const handleSelectTemplate = (tpl: (typeof ANALYSIS_TEMPLATES)[number]) => {
    setTemplateKey(tpl.key);
    if (tpl.key !== 'custom') {
      setMaxStage(tpl.maxStage);
    }
  };

  const handleSubmit = async () => {
    if (!datasetId || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await createJob({
        dataset_id: datasetId,
        name: jobName.trim() || `${selectedDataset?.name ?? datasetId} · 意图分析`,
        prompt_version: promptVersion,
        budget_cap: budgetCap,
        template: templateKey,
        max_stage: maxStage,
      });
      onClose();
      router.push(`/jobs/${encodeURIComponent(created.job_id)}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '发起分析任务失败');
    } finally {
      setSubmitting(false);
    }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-modal flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label="发起新分析任务"
    >
      <div
        className="fixed inset-0 bg-ink/20"
        onClick={onClose}
        aria-hidden="true"
      />

      <div className="relative z-10 flex h-full w-full max-w-[460px] flex-col justify-between border-l border-line bg-surface shadow-modal">
        <header className="flex items-center justify-between border-b border-line px-6 py-4">
          <div>
            <h2 className="font-display text-lg font-semi text-ink">发起新分析</h2>
            <p className="mt-0.5 text-xs text-ink-muted">
              复用已脱敏入库的数据集，无需重新上传原始文件
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭抽屉"
            className="inline-flex h-8 w-8 items-center justify-center rounded-sm text-ink-muted hover:bg-surface-hover hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </header>

        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {errorMsg ? (
            <div
              role="alert"
              className="rounded-sm border border-danger bg-danger-wash px-3.5 py-2.5 text-xs text-danger"
            >
              {errorMsg}
            </div>
          ) : null}

          {readyDatasets.length === 0 ? (
            <div className="rounded-md border border-line bg-surface-sunken p-5 text-sm text-ink-muted">
              <p>当前还没有已完成入库（会话数 &gt; 0）的数据集。</p>
              <Link
                href="/import"
                onClick={onClose}
                className="mt-3 inline-flex h-8 items-center rounded-sm bg-accent px-3.5 text-xs font-medium text-ink-inverse hover:bg-accent-hover"
              >
                前往导入对话日志
              </Link>
            </div>
          ) : (
            <>
              <label className="block text-xs font-medium text-ink">
                目标数据集
                <select
                  value={datasetId}
                  onChange={(e) => {
                    setDatasetId(e.target.value);
                    setNameTouched(false);
                  }}
                  className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                >
                  {readyDatasets.map((ds) => (
                    <option key={ds.id} value={ds.id}>
                      {ds.name}（{formatNumber(ds.committed_conversations ?? ds.row_total)} 条已入库）
                    </option>
                  ))}
                </select>
              </label>

              <div>
                <div className="mb-2 text-xs font-medium text-ink">分析模板</div>
                <div className="grid grid-cols-2 gap-2.5">
                  {ANALYSIS_TEMPLATES.map((tpl) => {
                    const active = templateKey === tpl.key;
                    return (
                      <button
                        key={tpl.key}
                        type="button"
                        onClick={() => handleSelectTemplate(tpl)}
                        className={`rounded-md border p-3 text-left transition-colors duration-fast ${
                          active
                            ? 'border-accent bg-surface-selected'
                            : 'border-line bg-surface hover:border-line-strong'
                        }`}
                      >
                        <div className="text-sm font-medium text-ink">{tpl.title}</div>
                        <p className="mt-1 text-2xs leading-4 text-ink-muted">{tpl.desc}</p>
                        <div className="mt-1.5 text-2xs text-accent">{tpl.estimateHint}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {templateKey === 'custom' ? (
                <label className="block text-xs font-medium text-ink">
                  自定义截止阶段
                  <select
                    value={maxStage}
                    onChange={(e) => setMaxStage(e.target.value as AnalysisMaxStage)}
                    className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                  >
                    <option value="label">仅打标（label）</option>
                    <option value="name">打标 + 聚类与命名（name）</option>
                    <option value="score">含机会分与需求卡片（score）</option>
                    <option value="evalgen">全流程含回归评测集（evalgen）</option>
                  </select>
                </label>
              ) : null}

              <label className="block text-xs font-medium text-ink">
                任务名称
                <input
                  type="text"
                  value={jobName}
                  onChange={(e) => {
                    setJobName(e.target.value);
                    setNameTouched(true);
                  }}
                  className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                />
              </label>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block text-xs font-medium text-ink">
                  Prompt 版本
                  <select
                    value={promptVersion}
                    onChange={(e) => setPromptVersion(e.target.value)}
                    className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                  >
                    <option value="v0.5">v0.5（推荐 · 全边界校准）</option>
                    <option value="v0.4">v0.4（拒答强化）</option>
                    <option value="v0.3">v0.3（对齐基线）</option>
                    <option value="v0.2">v0.2（加严证据）</option>
                    <option value="v0.1">v0.1（初版）</option>
                  </select>
                </label>

                <label className="block text-xs font-medium text-ink">
                  预算上限（元）
                  <input
                    type="number"
                    min={1}
                    step="1"
                    value={budgetCap}
                    onChange={(e) =>
                      setBudgetCap(Math.max(1, Number.parseFloat(e.target.value) || 1))
                    }
                    className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                  />
                </label>
              </div>

              <div className="rounded-sm border border-line bg-surface-sunken p-4">
                <div className="flex items-center justify-between text-xs text-ink-muted">
                  <span>实时预估（前 20 条脱敏会话实测）</span>
                  {estimating ? (
                    <span className="inline-flex items-center gap-1">
                      <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                      计算中
                    </span>
                  ) : null}
                </div>
                {estimate ? (
                  <div className="mt-3 space-y-2">
                    <div className="grid grid-cols-3 gap-3 text-sm tabular-nums">
                      <div>
                        <div className="text-2xs text-ink-muted">会话数</div>
                        <div className="mt-0.5 font-semi text-ink">
                          {formatNumber(estimate.conversation_count)} 条
                        </div>
                      </div>
                      <div>
                        <div className="text-2xs text-ink-muted">预计耗时</div>
                        <div className="mt-0.5 font-semi text-ink">
                          {formatDurationZh(estimate.duration_sec)}
                        </div>
                      </div>
                      <div>
                        <div className="text-2xs text-ink-muted">预计费用</div>
                        <div className="mt-0.5 font-semi text-ink">
                          ¥{estimate.cost.toFixed(2)}
                        </div>
                      </div>
                    </div>
                    <div className="border-t border-line pt-2 text-2xs text-ink-muted tabular-nums">
                      计费模型：{estimate.model} · 模板指纹：{estimate.prompt_version}
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 text-xs text-ink-muted">
                    {estimating ? '正在采样计算预计成本…' : '选择数据集后自动显示预计费用与耗时。'}
                  </p>
                )}
              </div>
            </>
          )}
        </div>

        <footer className="flex items-center justify-end gap-3 border-t border-line px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
          >
            取消
          </button>
          <button
            type="button"
            disabled={!datasetId || submitting || readyDatasets.length === 0}
            aria-disabled={!datasetId || submitting || readyDatasets.length === 0}
            onClick={() => void handleSubmit()}
            className={`inline-flex h-9 items-center rounded-sm px-5 text-sm font-medium transition-colors duration-fast tabular-nums ${
              !datasetId || submitting || readyDatasets.length === 0
                ? 'cursor-not-allowed border border-line bg-surface-sunken text-ink-disabled'
                : 'bg-accent text-ink-inverse hover:bg-accent-hover active:bg-accent-pressed'
            }`}
          >
            {submitting
              ? '正在启动…'
              : `开始分析 · ¥${estimate ? estimate.cost.toFixed(2) : '0.00'}`}
          </button>
        </footer>
      </div>
    </div>
  );
}
