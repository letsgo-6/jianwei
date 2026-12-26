'use client';

import { BookmarkCheck, Download, RefreshCw, RotateCcw } from 'lucide-react';
import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { OpportunityCard } from '@/components/domain/opportunity-card';
import { EmptyBlock } from '@/components/primitives/empty-block';
import { StatusBadge } from '@/components/primitives/status-badge';
import {
  computeLocalOpportunityScore,
  decideOpportunity,
  getJobOpportunitiesExportUrl,
  listJobOpportunities,
  type OpportunityListResponse,
  type OpportunityStatus,
  type OpportunityWeightsPayload,
} from '@/lib/api/opportunities';
import {
  getSettings,
  updateSettings,
  type ScoringProfile,
} from '@/lib/api/settings';
import { useJobProgressContext } from '@/lib/hooks/use-job-progress';

const FALLBACK_PROFILES: ScoringProfile[] = [
  { name: '均衡', w1: 1.0, w2: 1.0, w3: 1.0, w4: 1.0 },
  { name: '重失败', w1: 0.8, w2: 1.5, w3: 1.0, w4: 1.0 },
  { name: '重不满', w1: 0.8, w2: 1.0, w3: 1.0, w4: 1.6 },
  { name: '重价值', w1: 0.8, w2: 1.0, w3: 1.6, w4: 1.0 },
];

const SLIDER_FIELDS: Array<{
  key: keyof OpportunityWeightsPayload;
  label: string;
  hint: string;
}> = [
  { key: 'w1', label: 'w1 · 频次占比指数', hint: '调高突出高频问题簇' },
  { key: 'w2', label: 'w2 · 失败率指数', hint: '调高突出任务失败集中簇' },
  { key: 'w3', label: 'w3 · 业务价值指数', hint: '调高放大高价值大类预设权重' },
  { key: 'w4', label: 'w4 · 不满信号指数', hint: '调高优先处理负面体验簇' },
];

type StatusFilter = 'all' | OpportunityStatus;

function parseWeightParam(raw: string | null, fallback: number): number {
  if (raw === null) return fallback;
  const val = Number.parseFloat(raw);
  if (!Number.isFinite(val)) return fallback;
  return Math.min(2.0, Math.max(0.0, Number(val.toFixed(1))));
}

function parseStatusParam(raw: string | null): StatusFilter {
  if (raw === 'pending' || raw === 'adopted' || raw === 'ignored') return raw;
  return 'all';
}

function OpportunitiesContent() {
  const params = useParams<{ jobId: string }>();
  const searchParams = useSearchParams();
  const jobId = params?.jobId ?? '';
  const { job } = useJobProgressContext(jobId);
  const isDemo = Boolean(job?.is_demo);

  const [data, setData] = useState<OpportunityListResponse | null>(null);
  const [profiles, setProfiles] = useState<ScoringProfile[]>(FALLBACK_PROFILES);
  const [weights, setWeights] = useState<OpportunityWeightsPayload>(() => ({
    w1: parseWeightParam(searchParams.get('w1'), 1.0),
    w2: parseWeightParam(searchParams.get('w2'), 1.0),
    w3: parseWeightParam(searchParams.get('w3'), 1.0),
    w4: parseWeightParam(searchParams.get('w4'), 1.0),
  }));
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(() =>
    parseStatusParam(searchParams.get('status')),
  );
  const [showAll, setShowAll] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [savingTeamPreset, setSavingTeamPreset] = useState(false);
  const [teamPresetMsg, setTeamPresetMsg] = useState<string | null>(null);

  const hasExplicitUrlWeightsRef = useRef(
    searchParams.has('w1') ||
      searchParams.has('w2') ||
      searchParams.has('w3') ||
      searchParams.has('w4'),
  );

  const loadData = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError(null);
    try {
      const [oppRes, settingsRes] = await Promise.all([
        listJobOpportunities(jobId),
        getSettings().catch(() => null),
      ]);
      setData(oppRes);
      if (settingsRes?.scoring?.profiles?.length) {
        setProfiles(settingsRes.scoring.profiles);
      }
      if (!hasExplicitUrlWeightsRef.current) {
        setWeights(oppRes.weights);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '机会卡片加载失败');
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // 将滑块与筛选状态防抖同步写入 URL（replaceState 仅更新浏览器地址栏，不触发任何网络请求）
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const timer = window.setTimeout(() => {
      const next = new URLSearchParams(window.location.search);
      next.set('w1', weights.w1.toFixed(1));
      next.set('w2', weights.w2.toFixed(1));
      next.set('w3', weights.w3.toFixed(1));
      next.set('w4', weights.w4.toFixed(1));
      if (statusFilter === 'all') {
        next.delete('status');
      } else {
        next.set('status', statusFilter);
      }
      const qs = next.toString();
      const targetUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}`;
      if (targetUrl !== `${window.location.pathname}${window.location.search}`) {
        window.history.replaceState(null, '', targetUrl);
      }
    }, 80);
    return () => window.clearTimeout(timer);
  }, [weights, statusFilter]);

  const rankedItems = useMemo(() => {
    const items = data?.items ?? [];
    const enriched = items.map((item) => ({
      item,
      localScore: computeLocalOpportunityScore(item.components, weights),
    }));
    enriched.sort((a, b) => {
      const aIgnored = a.item.status === 'ignored' ? 1 : 0;
      const bIgnored = b.item.status === 'ignored' ? 1 : 0;
      if (aIgnored !== bIgnored) return aIgnored - bIgnored;
      if (b.localScore !== a.localScore) return b.localScore - a.localScore;
      return a.item.cluster_id.localeCompare(b.item.cluster_id);
    });
    return enriched.map((entry, idx) => ({
      ...entry,
      displayRank: idx + 1,
    }));
  }, [data, weights]);

  const filteredItems = useMemo(() => {
    const byStatus =
      statusFilter === 'all'
        ? rankedItems
        : rankedItems.filter((entry) => entry.item.status === statusFilter);
    if (showAll || statusFilter !== 'all') return byStatus;
    return byStatus.slice(0, 10);
  }, [rankedItems, showAll, statusFilter]);

  const handleWeightChange = (key: keyof OpportunityWeightsPayload, nextVal: number) => {
    setTeamPresetMsg(null);
    setWeights((prev) => ({
      ...prev,
      [key]: Number(nextVal.toFixed(1)),
    }));
  };

  const handleApplyProfile = (profile: ScoringProfile) => {
    setTeamPresetMsg(null);
    setWeights({
      w1: profile.w1,
      w2: profile.w2,
      w3: profile.w3,
      w4: profile.w4,
    });
  };

  const handleSaveAsTeamProfile = async () => {
    setSavingTeamPreset(true);
    setTeamPresetMsg(null);
    setActionError(null);
    try {
      const current = await getSettings();
      const existingProfiles = current.scoring?.profiles ?? [...FALLBACK_PROFILES];
      const customName = '团队默认';
      const nextProfiles = existingProfiles.some((p) => p.name === customName)
        ? existingProfiles.map((p) => (p.name === customName ? { name: customName, ...weights } : p))
        : [...existingProfiles, { name: customName, ...weights }];

      const saved = await updateSettings({
        ...current,
        scoring: {
          active_profile: customName,
          profiles: nextProfiles,
          category_value_weights: current.scoring?.category_value_weights ?? {},
        },
      });
      if (saved.scoring?.profiles?.length) {
        setProfiles(saved.scoring.profiles);
      }
      setTeamPresetMsg('已保存为团队默认口径（全局设置即时生效）');
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '保存团队口径失败');
    } finally {
      setSavingTeamPreset(false);
    }
  };

  const handleDecide = useCallback(
    async (
      opportunityId: string,
      status: OpportunityStatus,
      ignoreReason?: string | null,
    ) => {
      setSubmittingId(opportunityId);
      setActionError(null);
      try {
        const res = await decideOpportunity(opportunityId, {
          status,
          ignore_reason: ignoreReason ?? null,
        });
        setData((prev) => {
          if (!prev) return prev;
          const nextItems = prev.items.map((item) =>
            item.id === opportunityId ? res.opportunity : item,
          );
          return {
            ...prev,
            items: nextItems,
            adopted_count: res.adopted_count,
            ignored_count: res.ignored_count,
            pending_count: res.pending_count,
            north_star_adoption_rate: res.north_star_adoption_rate,
          };
        });
      } catch (err) {
        setActionError(err instanceof Error ? err.message : '更新决策状态失败');
      } finally {
        setSubmittingId(null);
      }
    },
    [],
  );

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <div className="h-16 rounded-sm border border-line bg-surface-sunken" />
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_1fr]">
          <div className="h-96 rounded-sm border border-line bg-surface-sunken" />
          <div className="space-y-3">
            <div className="h-36 rounded-sm border border-line bg-surface-sunken" />
            <div className="h-36 rounded-sm border border-line bg-surface-sunken" />
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <EmptyBlock
        title="机会排序数据暂不可用"
        description={error}
        action={
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            重新加载
          </button>
        }
      />
    );
  }

  const totalCount = data?.total ?? 0;

  return (
    <div className="space-y-5">
      {/* 顶部摘要与北极星采纳统计（去白框平铺于纸底，导出降为次按钮避免多主色焦点） */}
      <section className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-display text-xl font-semi text-ink">
              机会排序与需求卡片
            </h1>
            <StatusBadge variant="accent">
              当前采纳率 {((data?.north_star_adoption_rate ?? 0) * 100).toFixed(1)}%
            </StatusBadge>
          </div>
          <p className="mt-1 text-xs text-ink-muted">
            已生成 <span className="font-mono text-ink tabular-nums">{totalCount}</span> 张卡片 ·
            已采纳 <span className="font-mono text-success tabular-nums">{data?.adopted_count ?? 0}</span> ·
            已忽略 <span className="font-mono text-ink-muted tabular-nums">{data?.ignored_count ?? 0}</span> ·
            待决策 <span className="font-mono text-ink tabular-nums">{data?.pending_count ?? 0}</span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            href="/settings?section=weights"
            className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
          >
            配置大类业务价值权重
          </Link>
          <a
            href={getJobOpportunitiesExportUrl(jobId, weights)}
            download
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3.5 text-xs font-medium text-ink hover:bg-surface-hover"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            导出全部 Markdown
          </a>
        </div>
      </section>

      {(data?.excluded_filtered_count ?? 0) > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-line bg-surface-sunken px-4 py-2 text-xs text-ink-muted">
          <span className="tabular-nums">
            已联动意图地图人工叠加层：自动隐藏 {data?.excluded_filtered_count} 张关联簇已被排除或合并吸收的旧卡片。
          </span>
          <Link
            href={`/jobs/${encodeURIComponent(jobId)}/map`}
            className="font-medium text-accent hover:underline"
          >
            管理已调整簇 →
          </Link>
        </div>
      ) : null}

      {actionError ? (
        <div
          role="alert"
          className="rounded-sm border border-danger/40 bg-danger-wash px-4 py-2.5 text-xs text-danger"
        >
          {actionError}
        </div>
      ) : null}

      {totalCount === 0 ? (
        <EmptyBlock
          title="尚未生成机会排序卡片"
          description="请等待任务运行到「生成需求卡片（score）」阶段，或确认当前数据集存在需要改进的失败会话簇。"
          action={
            <Link
              href={`/jobs/${encodeURIComponent(jobId)}`}
              className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse hover:bg-accent-hover"
            >
              返回任务监控
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[320px_minmax(0,816px)]">
          {/* 左 320px 粘滞控制栏：本地零请求实时重排 */}
          <aside className="space-y-4 rounded-sm border border-line bg-surface p-4 lg:sticky lg:top-20">
            <div>
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semi text-ink">权重公式调节</h2>
                <span className="font-mono text-[11px] text-ink-muted">本地实时重排</span>
              </div>
              <p className="mt-1 rounded-xs bg-surface-sunken px-2.5 py-1.5 font-mono text-[11px] text-ink-muted">
                share^w1 × failure^w2 × value^w3 × dsat^w4
              </p>
            </div>

            {/* 预设口径切换 */}
            <div>
              <div className="mb-1.5 text-xs font-medium text-ink-muted">快速口径预设</div>
              <div className="flex flex-wrap gap-1.5">
                {profiles.map((prof) => {
                  const isActive =
                    Math.abs(prof.w1 - weights.w1) < 0.01 &&
                    Math.abs(prof.w2 - weights.w2) < 0.01 &&
                    Math.abs(prof.w3 - weights.w3) < 0.01 &&
                    Math.abs(prof.w4 - weights.w4) < 0.01;
                  return (
                    <button
                      key={prof.name}
                      type="button"
                      onClick={() => handleApplyProfile(prof)}
                      className={`rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors ${
                        isActive
                          ? 'border-accent bg-accent-wash text-accent'
                          : 'border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink'
                      }`}
                    >
                      {prof.name}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* 4 个指数滑块 */}
            <div className="space-y-3 border-t border-line pt-3">
              {SLIDER_FIELDS.map((field) => (
                <div key={field.key}>
                  <div className="flex items-center justify-between text-xs">
                    <label htmlFor={`slider-${field.key}`} className="font-medium text-ink">
                      {field.label}
                    </label>
                    <span className="font-mono font-semi text-accent tabular-nums">
                      {weights[field.key].toFixed(1)}
                    </span>
                  </div>
                  <input
                    id={`slider-${field.key}`}
                    type="range"
                    min={0}
                    max={2}
                    step={0.1}
                    value={weights[field.key]}
                    onChange={(e) => handleWeightChange(field.key, Number(e.target.value))}
                    className="mt-1 h-1.5 w-full cursor-pointer accent-accent"
                  />
                  <p className="mt-0.5 text-[11px] text-ink-muted">{field.hint}</p>
                </div>
              ))}
            </div>

            {/* 重置与保存为团队口径 */}
            <div className="flex flex-col gap-2 border-t border-line pt-3">
              {isDemo ? (
                <span className="py-1 text-[13px] text-ink-muted">
                  示例报告不支持保存为团队口径
                </span>
              ) : (
                <button
                  type="button"
                  disabled={savingTeamPreset}
                  aria-disabled={savingTeamPreset}
                  onClick={() => void handleSaveAsTeamProfile()}
                  className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-accent bg-accent-wash px-3 text-xs font-medium text-accent hover:bg-accent hover:text-ink-inverse disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  <BookmarkCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  {savingTeamPreset ? '保存中…' : '保存为团队口径'}
                </button>
              )}
              <button
                type="button"
                onClick={() => handleApplyProfile({ name: '均衡', w1: 1.0, w2: 1.0, w3: 1.0, w4: 1.0 })}
                className="inline-flex h-8 items-center justify-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs text-ink-muted hover:text-ink"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                恢复默认 (1.0)
              </button>
              {teamPresetMsg ? (
                <p className="text-xs text-success">{teamPresetMsg}</p>
              ) : null}
            </div>

            {/* 状态筛选 */}
            <div className="border-t border-line pt-3">
              <div className="mb-1.5 text-xs font-medium text-ink-muted">按决策状态筛选</div>
              <div className="grid grid-cols-2 gap-1.5">
                {(
                  [
                    { key: 'all', label: `全部 (${totalCount})` },
                    { key: 'pending', label: `待决策 (${data?.pending_count ?? 0})` },
                    { key: 'adopted', label: `已采纳 (${data?.adopted_count ?? 0})` },
                    { key: 'ignored', label: `已忽略 (${data?.ignored_count ?? 0})` },
                  ] as const
                ).map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setStatusFilter(item.key)}
                    className={`rounded-sm border px-2.5 py-1.5 text-left text-xs font-medium transition-colors ${
                      statusFilter === item.key
                        ? 'border-accent bg-accent-wash text-accent'
                        : 'border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink'
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          </aside>

          {/* 右侧 Top-10 需求卡片列 */}
          <div className="space-y-3">
            {filteredItems.length === 0 ? (
              <EmptyBlock
                title="当前筛选下没有匹配的机会卡"
                description="请切换左侧决策状态筛选条件或调高查看数量。"
                action={
                  <button
                    type="button"
                    onClick={() => setStatusFilter('all')}
                    className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                  >
                    显示全部卡片
                  </button>
                }
              />
            ) : (
              <>
                {filteredItems.map(({ item, localScore, displayRank }, idx) => (
                  <OpportunityCard
                    key={item.id}
                    opportunity={item}
                    displayRank={displayRank}
                    displayScore={localScore}
                    isPrimaryAction={idx === 0 && item.status === 'pending'}
                    submitting={submittingId === item.id}
                    readOnly={isDemo}
                    onDecide={handleDecide}
                  />
                ))}

                {statusFilter === 'all' && rankedItems.length > 10 ? (
                  <div className="flex justify-center pt-2">
                    <button
                      type="button"
                      onClick={() => setShowAll((prev) => !prev)}
                      className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-4 text-xs font-medium text-ink hover:bg-surface-hover"
                    >
                      {showAll
                        ? '仅展示 Top 10 优先级卡片'
                        : `展开查看全部 ${rankedItems.length} 张候选卡片`}
                    </button>
                  </div>
                ) : null}

                {(data?.unclassified_failed_count ?? 0) > 0 ? (
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-sm border border-line bg-surface-sunken px-4 py-2.5 text-xs text-ink-muted">
                    <span className="tabular-nums">
                      另有 {data?.unclassified_failed_count} 条未归类长尾失败会话（分布在{' '}
                      {data?.unclassified_cluster_count} 个长尾小簇），未纳入自动机会排序，建议前往意图地图人工拆分或归并。
                    </span>
                    <Link
                      href={`/jobs/${encodeURIComponent(jobId)}/map?show_other=1`}
                      className="shrink-0 font-medium text-accent hover:underline"
                    >
                      去意图地图拆分 →
                    </Link>
                  </div>
                ) : null}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default function JobOpportunitiesPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-4">
          <div className="h-16 rounded-sm border border-line bg-surface-sunken" />
          <div className="h-80 rounded-sm border border-line bg-surface-sunken" />
        </div>
      }
    >
      <OpportunitiesContent />
    </Suspense>
  );
}
