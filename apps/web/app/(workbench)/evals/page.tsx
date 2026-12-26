'use client';

import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Download,
  FileCode2,
  RefreshCw,
} from 'lucide-react';
import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';

import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import {
  getEvalCasesExportUrl,
  listEvalGateReports,
  listEvalRuns,
  listEvalSets,
  type EvalGateReportRead,
  type EvalRunRead,
  type EvalSetSummary,
} from '@/lib/api/evalcases';
import { formatDateTime } from '@/lib/format';

type EvalsTab = 'sets' | 'calibration' | 'gates';

const FAILURE_CODES = ['F-HAL', 'F-OFF', 'F-INT', 'F-KNO', 'F-TOOL', 'F-REF'] as const;

function parseTab(raw: string | null): EvalsTab {
  if (raw === 'calibration' || raw === 'gates') return raw;
  return 'sets';
}

function pct(val: number): string {
  return `${(val * 100).toFixed(1)}%`;
}

function EvalsCenterContent() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [tab, setTab] = useState<EvalsTab>(() => parseTab(searchParams.get('tab')));

  const [sets, setSets] = useState<EvalSetSummary[]>([]);
  const [runs, setRuns] = useState<EvalRunRead[]>([]);
  const [reports, setReports] = useState<EvalGateReportRead[]>([]);
  const [selectedReportName, setSelectedReportName] = useState<string>('');
  const [expandedBadcaseKey, setExpandedBadcaseKey] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [setsRes, runsRes, reportsRes] = await Promise.all([
        listEvalSets(),
        listEvalRuns(),
        listEvalGateReports(),
      ]);
      setSets(setsRes.items);
      setRuns(runsRes.items);
      setReports(reportsRes.items);
      setSelectedReportName((prev) => {
        if (prev && reportsRes.items.some((r) => r.filename === prev)) return prev;
        return reportsRes.items[0]?.filename ?? '';
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : '无法加载评测中心数据');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSelectTab = (next: EvalsTab) => {
    setTab(next);
    if (typeof window !== 'undefined') {
      const sp = new URLSearchParams(window.location.search);
      if (next === 'sets') sp.delete('tab');
      else sp.set('tab', next);
      const qs = sp.toString();
      window.history.replaceState(null, '', `${pathname}${qs ? `?${qs}` : ''}`);
    }
  };

  const selectedReport = useMemo(
    () => reports.find((r) => r.filename === selectedReportName) ?? reports[0] ?? null,
    [reports, selectedReportName],
  );

  const calibrationDelta = useMemo(() => {
    if (runs.length < 2) return null;
    const first = runs[0];
    const latest = runs[runs.length - 1];
    return {
      first,
      latest,
      accDiff: (latest.domain_accuracy - first.domain_accuracy) * 100,
      kappaDiff: latest.kappa - first.kappa,
      evDiff: (latest.evidence_valid_rate - first.evidence_valid_rate) * 100,
    };
  }, [runs]);

  const formatSigned = (n: number, suffix = '') => `${n >= 0 ? '+' : ''}${n.toFixed(1)}${suffix}`;

  return (
    <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
      <header className="flex min-h-[72px] flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-xl font-semi text-ink">评测集</h1>
          <p className="mt-1 text-sm text-ink-muted">
            回归用例资产、打标 Prompt 校准演进档案与 6 项发版门禁对比报告
          </p>
        </div>
        <Link
          href="/import"
          className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink hover:bg-surface-hover"
        >
          发起新分析任务
        </Link>
      </header>

      {/* 三页签导航 */}
      <nav aria-label="评测中心视图切换" className="mt-2 flex h-11 items-center gap-6 border-b border-line">
        {(
          [
            { key: 'sets', label: `回归用例资产`, count: sets.length },
            { key: 'calibration', label: `打标校准档案`, count: runs.length },
            { key: 'gates', label: `门禁报告对比`, count: reports.length },
          ] as const
        ).map((item) => {
          const active = tab === item.key;
          return (
            <button
              key={item.key}
              type="button"
              onClick={() => handleSelectTab(item.key)}
              className={`inline-flex h-full items-center gap-1.5 border-b-2 text-sm font-medium transition-colors ${
                active
                  ? 'border-accent text-ink'
                  : 'border-transparent text-ink-muted hover:text-ink'
              }`}
            >
              <span>{item.label}</span>
              <span className="font-mono text-xs text-ink-muted tabular-nums">{item.count}</span>
            </button>
          );
        })}
      </nav>

      <div className="mt-6">
        {loading ? (
          <div className="space-y-3">
            <div className="h-24 rounded-sm border border-line bg-surface-sunken" />
            <div className="h-24 rounded-sm border border-line bg-surface-sunken" />
          </div>
        ) : error ? (
          <EmptyBlock
            title="评测中心加载失败"
            description={error}
            action={
              <button
                type="button"
                onClick={() => void loadAll()}
                className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                重新加载
              </button>
            }
          />
        ) : tab === 'sets' ? (
          sets.length === 0 ? (
            <EmptyBlock
              title="尚无已生成的回归评测集"
              description="完成日志分析任务（或进入任意已分析任务的簇详情 / 机会卡片）后，即可生成并在此审核导出。"
              action={
                <Link
                  href="/"
                  className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
                >
                  返回工作台查看任务
                </Link>
              }
            />
          ) : (
            <div className="divide-y divide-line rounded-sm border border-line bg-surface">
              {sets.map((item, idx) => {
                const exportStatus = item.confirmed_count > 0 ? 'confirmed' : 'all';
                return (
                  <div
                    key={item.job_id}
                    className="flex flex-wrap items-center justify-between gap-4 px-5 py-4"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <Link
                          href={`/jobs/${encodeURIComponent(item.job_id)}/evals`}
                          className="font-display text-base font-medium text-ink hover:text-accent hover:underline"
                        >
                          {item.job_name}
                        </Link>
                        <StatusBadge variant={item.confirmed_count > 0 ? 'success' : 'neutral'}>
                          已确认 {item.confirmed_count} / {item.total_primary}
                        </StatusBadge>
                        <StatusBadge variant="accent">
                          通过率 {(item.approval_rate * 100).toFixed(0)}%
                        </StatusBadge>
                      </div>
                      <p className="text-xs text-ink-muted tabular-nums">
                        数据集：{item.dataset_name} · 待审 {item.draft_count} · 已驳回{' '}
                        {item.rejected_count} · 簇内去重折叠 {item.dedup_folded_count} 条 ·{' '}
                        {formatDateTime(item.created_at)}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <a
                        href={getEvalCasesExportUrl(item.job_id, 'promptfoo', exportStatus)}
                        download
                        className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                      >
                        <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
                        promptfoo.yaml
                      </a>
                      <a
                        href={getEvalCasesExportUrl(item.job_id, 'jsonl', exportStatus)}
                        download
                        className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        导出 JSONL
                      </a>
                      <Link
                        href={`/jobs/${encodeURIComponent(item.job_id)}/evals`}
                        className={
                          idx === 0
                            ? 'inline-flex h-8 items-center gap-1.5 rounded-sm bg-accent px-3.5 text-xs font-medium text-ink-inverse hover:bg-accent-hover'
                            : 'inline-flex h-8 items-center gap-1.5 rounded-sm border border-accent bg-surface px-3.5 text-xs font-medium text-accent hover:bg-accent-wash'
                        }
                      >
                        进入审核台
                        <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )
        ) : tab === 'calibration' ? (
          runs.length === 0 ? (
            <EmptyBlock
              title="还没有打标校准记录"
              description="运行 scripts/eval_labels.py 对黄金校准集评估 Prompt 版本后，结果会自动沉淀到 eval_runs 表并在此展示演进曲线。"
            />
          ) : (
            <div className="space-y-6">
              {calibrationDelta ? (
                <section className="grid grid-cols-1 gap-4 border-b border-line pb-6 md:grid-cols-3">
                  <div className="rounded-sm border border-line bg-surface px-5 py-4">
                    <div className="text-xs text-ink-muted">领域准确率演进</div>
                    <div className="mt-1 flex items-baseline gap-2.5 tabular-nums">
                      <span className="font-display text-2xl font-semi text-ink">
                        {pct(calibrationDelta.latest.domain_accuracy)}
                      </span>
                      <span className="text-xs font-medium text-success">
                        {formatSigned(calibrationDelta.accDiff, '%')}
                      </span>
                    </div>
                    <div className="mt-1 text-2xs text-ink-muted tabular-nums">
                      {calibrationDelta.first.label_prompt_version}（{pct(calibrationDelta.first.domain_accuracy)}）→{' '}
                      {calibrationDelta.latest.label_prompt_version}
                    </div>
                  </div>
                  <div className="rounded-sm border border-line bg-surface px-5 py-4">
                    <div className="text-xs text-ink-muted">Cohen&apos;s Kappa 一致性</div>
                    <div className="mt-1 flex items-baseline gap-2.5 tabular-nums">
                      <span className="font-display text-2xl font-semi text-ink">
                        {calibrationDelta.latest.kappa.toFixed(4)}
                      </span>
                      <span className="text-xs font-medium text-success">
                        {calibrationDelta.kappaDiff >= 0 ? '+' : ''}
                        {calibrationDelta.kappaDiff.toFixed(4)}
                      </span>
                    </div>
                    <div className="mt-1 text-2xs text-ink-muted tabular-nums">
                      基线 {calibrationDelta.first.kappa.toFixed(4)}（门槛 ≥ 0.7500）
                    </div>
                  </div>
                  <div className="rounded-sm border border-line bg-surface px-5 py-4">
                    <div className="text-xs text-ink-muted">Evidence 原文实串有效率</div>
                    <div className="mt-1 flex items-baseline gap-2.5 tabular-nums">
                      <span className="font-display text-2xl font-semi text-ink">
                        {pct(calibrationDelta.latest.evidence_valid_rate)}
                      </span>
                      <span className="text-xs font-medium text-success">
                        {formatSigned(calibrationDelta.evDiff, '%')}
                      </span>
                    </div>
                    <div className="mt-1 text-2xs text-ink-muted tabular-nums">
                      基线 {pct(calibrationDelta.first.evidence_valid_rate)}（门槛 = 100.0%）
                    </div>
                  </div>
                </section>
              ) : null}

              <div className="overflow-x-auto rounded-sm border border-line bg-surface">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="h-10 border-b border-line bg-surface-sunken text-xs font-medium text-ink-muted">
                      <th className="px-4 font-medium">Prompt 版本指纹</th>
                      <th className="px-4 font-medium">模型</th>
                      <th className="px-4 text-right font-medium">样本量</th>
                      <th className="px-4 text-right font-medium">领域准确率</th>
                      <th className="px-4 text-right font-medium">Kappa</th>
                      <th className="px-4 text-right font-medium">证据有效率</th>
                      {FAILURE_CODES.map((code) => (
                        <th key={code} className="px-3 text-right font-mono font-medium">
                          {code}
                        </th>
                      ))}
                      <th className="px-4 text-right font-medium">时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((r) => (
                      <tr
                        key={r.id}
                        className="h-12 border-b border-line text-xs last:border-b-0 hover:bg-surface-hover"
                      >
                        <td className="px-4 font-mono font-medium text-ink">
                          {r.label_prompt_version}
                        </td>
                        <td className="px-4 font-mono text-ink-muted">{r.model}</td>
                        <td className="px-4 text-right text-ink tabular-nums">{r.sample_size}</td>
                        <td className="px-4 text-right font-medium text-ink tabular-nums">
                          {pct(r.domain_accuracy)}
                        </td>
                        <td className="px-4 text-right text-ink tabular-nums">
                          {r.kappa.toFixed(4)}
                        </td>
                        <td className="px-4 text-right tabular-nums">
                          <span
                            className={
                              r.evidence_valid_rate >= 1.0
                                ? 'font-medium text-success'
                                : 'text-warn-text'
                            }
                          >
                            {pct(r.evidence_valid_rate)}
                          </span>
                        </td>
                        {FAILURE_CODES.map((code) => {
                          const v = r.failure_recall[code];
                          return (
                            <td key={code} className="px-3 text-right text-ink-muted tabular-nums">
                              {typeof v === 'number' ? `${(v * 100).toFixed(0)}%` : '—'}
                            </td>
                          );
                        })}
                        <td className="px-4 text-right text-ink-muted tabular-nums">
                          {formatDateTime(r.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )
        ) : reports.length === 0 ? (
          <EmptyBlock
            title="未找到门禁评测报告"
            description="在 data/exports/ 目录下放入 eval_*.json 回归对比报告后，此页签将自动解析展示门禁结果与 Badcase 归因。"
          />
        ) : (
          <div className="space-y-6">
            {/* 报告切换列表 */}
            <div className="flex flex-wrap gap-2">
              {reports.map((rep) => {
                const active = selectedReport?.filename === rep.filename;
                const allModelsGreen = rep.models.length > 0 && rep.models.every((m) => m.all_gates_passed);
                return (
                  <button
                    key={rep.filename}
                    type="button"
                    onClick={() => {
                      setSelectedReportName(rep.filename);
                      setExpandedBadcaseKey(null);
                    }}
                    className={`inline-flex items-center gap-2 rounded-sm border px-3 py-2 text-left text-xs transition-colors ${
                      active
                        ? 'border-accent bg-surface-selected font-medium text-ink'
                        : 'border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink'
                    }`}
                  >
                    <span className="font-mono">{rep.filename.replace(/^eval_|\.json$/g, '')}</span>
                    <StatusBadge variant={allModelsGreen ? 'success' : 'warn'}>
                      {allModelsGreen ? '门禁全过' : '含未过项'}
                    </StatusBadge>
                  </button>
                );
              })}
            </div>

            {selectedReport ? (
              <div className="space-y-6">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3 text-xs text-ink-muted tabular-nums">
                  <div>
                    <span className="font-medium text-ink">{selectedReport.evalset_name}</span> ·{' '}
                    样本量 {selectedReport.sample_size} · 裁判模型{' '}
                    <span className="font-mono text-ink">{selectedReport.judge_model || '—'}</span>
                    {selectedReport.system_prompt_hash ? (
                      <>
                        {' '}
                        · System Prompt{' '}
                        <span className="font-mono text-ink">
                          #{selectedReport.system_prompt_hash}
                        </span>
                      </>
                    ) : null}
                  </div>
                  <span>更新于 {formatDateTime(selectedReport.updated_at)}</span>
                </div>

                {/* 参评模型对比卡 */}
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {selectedReport.models.map((m) => {
                    const passedGates = m.gates.filter((g) => g.ok).length;
                    return (
                      <section
                        key={m.model}
                        className="space-y-4 rounded-md border border-line bg-surface p-5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div>
                            <h2 className="font-mono text-base font-semi text-ink">{m.model}</h2>
                            <p className="mt-0.5 text-xs text-ink-muted tabular-nums">
                              整体通过 {m.overall.passed} / {m.overall.total}（{pct(m.overall.rate)}）
                              {m.wall_time_sec != null ? ` · 耗时 ${m.wall_time_sec.toFixed(1)}s` : ''}
                            </p>
                          </div>
                          <StatusBadge variant={m.all_gates_passed ? 'success' : 'warn'}>
                            门禁 {passedGates} / {m.gates.length}
                          </StatusBadge>
                        </div>

                        <div className="grid grid-cols-3 gap-3 rounded-sm bg-surface-sunken px-3.5 py-2.5 text-xs tabular-nums">
                          <div>
                            <div className="text-2xs text-ink-muted">P50 延迟</div>
                            <div className="mt-0.5 font-mono font-medium text-ink">
                              {m.latency_ms.p50 != null
                                ? `${(m.latency_ms.p50 / 1000).toFixed(2)}s`
                                : '—'}
                            </div>
                          </div>
                          <div>
                            <div className="text-2xs text-ink-muted">候选成本</div>
                            <div className="mt-0.5 font-mono font-medium text-ink">
                              ¥{(m.candidate_usage.cost_cny ?? 0).toFixed(4)}
                            </div>
                          </div>
                          <div>
                            <div className="text-2xs text-ink-muted">裁判成本</div>
                            <div className="mt-0.5 font-mono font-medium text-ink">
                              ¥{(m.judge_usage.cost_cny ?? 0).toFixed(4)}
                            </div>
                          </div>
                        </div>

      {/* 6 项发版门禁红绿灯 */}
                        {m.gates.length > 0 ? (
                          <div className="space-y-1.5">
                            <div className="text-xs font-medium text-ink">发版门禁核验</div>
                            <ul className="divide-y divide-line rounded-sm border border-line">
                              {m.gates.map((g, gIdx) => (
                                <li
                                  key={`${m.model}-gate-${gIdx}`}
                                  className="flex items-start justify-between gap-3 px-3 py-2 text-xs"
                                >
                                  <div className="min-w-0 flex-1">
                                    <div className="text-ink">{g.gate}</div>
                                    <div className="mt-0.5 font-mono text-2xs text-ink-muted tabular-nums">
                                      {g.actual}
                                    </div>
                                  </div>
                                  <div className="shrink-0 whitespace-nowrap">
                                    <StatusBadge variant={g.ok ? 'success' : 'danger'}>
                                      {g.ok ? '通过' : '未过'}
                                    </StatusBadge>
                                  </div>
                                </li>
                              ))}
                            </ul>
                          </div>
                        ) : null}

                        {/* 失败维度通过率 */}
                        <div className="space-y-1.5">
                          <div className="text-xs font-medium text-ink">按失败类型通过率</div>
                          <div className="grid grid-cols-3 gap-2 text-xs tabular-nums">
                            {FAILURE_CODES.map((code) => {
                              const b = m.by_failure_type[code];
                              if (!b) return null;
                              return (
                                <div
                                  key={code}
                                  className="flex items-center justify-between rounded-xs border border-line bg-surface-sunken px-2.5 py-1.5"
                                >
                                  <span className="font-mono text-ink-muted">{code}</span>
                                  <span
                                    className={`font-medium ${
                                      b.rate >= 0.8 ? 'text-ink' : 'text-danger'
                                    }`}
                                  >
                                    {b.passed}/{b.total}
                                  </span>
                                </div>
                              );
                            })}
                          </div>
                        </div>

                        {/* Badcase 折叠归因 */}
                        <div className="border-t border-line pt-3">
                          <div className="text-xs font-medium text-ink tabular-nums">
                            未通过 Badcase（{m.badcases.length} 条）
                          </div>
                          {m.badcases.length === 0 ? (
                            <p className="mt-1.5 text-xs text-success">全部用例均通过裁判核验。</p>
                          ) : (
                            <ul className="mt-2 space-y-2">
                              {m.badcases.map((bc) => {
                                const bKey = `${m.model}:${bc.id}`;
                                const expanded = expandedBadcaseKey === bKey;
                                return (
                                  <li
                                    key={bKey}
                                    className="rounded-sm border border-line bg-surface-sunken"
                                  >
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setExpandedBadcaseKey(expanded ? null : bKey)
                                      }
                                      className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs"
                                    >
                                      <div className="flex min-w-0 items-center gap-2">
                                        {expanded ? (
                                          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                                        ) : (
                                          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                                        )}
                                        <span className="font-mono font-medium text-ink">
                                          {bc.id}
                                        </span>
                                        <span className="font-mono text-2xs text-ink-muted">
                                          {bc.failure_type}
                                        </span>
                                        <span className="truncate text-ink-muted">
                                          {bc.domain}
                                        </span>
                                      </div>
                                    </button>
                                    {expanded ? (
                                      <div className="space-y-2 border-t border-line px-3 py-2.5 text-xs">
                                        {bc.cluster ? (
                                          <div className="text-ink-muted">{bc.cluster}</div>
                                        ) : null}
                                        <p className="text-ink">{bc.reason}</p>
                                        {bc.failed_clauses.length > 0 ? (
                                          <ul className="space-y-1.5 border-l-2 border-danger pl-3">
                                            {bc.failed_clauses.map((cl, cIdx) => (
                                              <li key={cIdx} className="space-y-0.5">
                                                <div className="font-medium text-danger">
                                                  [{cl.kind}] {cl.clause}
                                                </div>
                                                {cl.note ? (
                                                  <div className="text-ink-muted">{cl.note}</div>
                                                ) : null}
                                              </li>
                                            ))}
                                          </ul>
                                        ) : null}
                                      </div>
                                    ) : null}
                                  </li>
                                );
                              })}
                            </ul>
                          )}
                        </div>
                      </section>
                    );
                  })}
                </div>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}

export default function EvalsEntryPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
          <div className="h-24 rounded-sm border border-line bg-surface-sunken" />
        </div>
      }
    >
      <EvalsCenterContent />
    </Suspense>
  );
}
