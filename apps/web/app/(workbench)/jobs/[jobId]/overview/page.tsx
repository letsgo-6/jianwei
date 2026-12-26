'use client';

import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { RefreshCw } from 'lucide-react';
import { Suspense, useCallback, useEffect, useState } from 'react';

import { HeatmapChart } from '@/components/charts/heatmap-chart';
import { SignalBarChart } from '@/components/charts/signal-bar-chart';
import { TreemapChart } from '@/components/charts/treemap-chart';
import { getJobOverview, type JobOverviewResponse } from '@/lib/api/insights';
import { formatDateTime } from '@/lib/format';

const FOUR_QUESTIONS = [
  { num: '01', label: '在做什么', targetId: 'sec-intent-map' },
  { num: '02', label: '在哪失败', targetId: 'sec-failure-dist' },
  { num: '03', label: '先做什么', targetId: 'sec-next-actions' },
  { num: '04', label: '怎么防复发', targetId: 'sec-next-actions' },
] as const;

function JobOverviewContent() {
  const params = useParams<{ jobId: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const jobId = params?.jobId ?? '';

  const [data, setData] = useState<JobOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeAnchor, setActiveAnchor] = useState<string>('01');
  const [showTable, setShowTable] = useState<boolean>(searchParams.get('view') === 'table');
  const [highlightedBin, setHighlightedBin] = useState<number | null>(null);
  const [focusedL2Id, setFocusedL2Id] = useState<string | null>(null);
  const [zoomedL2Id, setZoomedL2Id] = useState<string | null>(null);
  const [zoomTarget, setZoomTarget] = useState<{ clusterId: string; nonce: number } | null>(null);

  useEffect(() => {
    setShowTable(searchParams.get('view') === 'table');
  }, [searchParams]);

  const toggleTableView = useCallback(() => {
    setShowTable((prev) => !prev);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const sp = new URLSearchParams(window.location.search);
    const hasTable = sp.get('view') === 'table';
    if (hasTable === showTable) return;
    if (showTable) sp.set('view', 'table');
    else sp.delete('view');
    const qs = sp.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${qs ? `?${qs}` : ''}`);
  }, [showTable]);

  const loadOverview = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await getJobOverview(jobId);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '洞察看板数据加载失败');
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const scrollToSection = (num: string, targetId: string) => {
    setActiveAnchor(num);
    const el = document.getElementById(targetId);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  if (loading && !data) {
    return (
      <div className="space-y-8">
        <div className="flex h-14 items-center justify-between border-b border-line pb-3">
          <div className="h-5 w-72 rounded-sm bg-surface-sunken" />
          <div className="h-7 w-24 rounded-sm bg-surface-sunken" />
        </div>
        <div className="flex h-[420px] items-center justify-center rounded-sm bg-surface-sunken text-xs text-ink-muted">
          正在绘制意图地图…
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="max-w-reading-col rounded-md border border-danger bg-danger-wash p-6 text-sm text-danger">
        <h2 className="font-display text-lg font-semi">洞察看板没能加载</h2>
        <p className="mt-1">{error ?? '未知错误'}</p>
        <div className="mt-4 flex items-center gap-3">
          <button
            type="button"
            onClick={() => void loadOverview()}
            className="inline-flex h-8 items-center gap-1.5 rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            重试
          </button>
          <Link href={`/jobs/${jobId}`} className="text-xs font-medium text-ink underline">
            查看运行监控 →
          </Link>
        </div>
      </div>
    );
  }

  const { totals, kpis, map, heatmap, signals, redactions, data_quality } = data;
  const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

  const handleCategoryRowClick = (groupId: string, hasChildren: boolean) => {
    if (!showTable && hasChildren && zoomedL2Id !== groupId) {
      setZoomTarget({ clusterId: groupId, nonce: Date.now() });
      return;
    }
    router.push(`/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(groupId)}`);
  };

  return (
    <div className="space-y-8">
      {/* 56px 报告头 */}
      <header className="flex min-h-14 flex-wrap items-center justify-between gap-4 border-b border-line pb-3">
        <div className="min-w-0">
          <div className="text-sm font-medium text-ink tabular-nums">
            {data.finished_at ? `${formatDateTime(data.finished_at)} · ` : ''}
            {data.dataset_name} · {totals.labeled.toLocaleString('zh-CN')} 条已打标会话
          </div>
          {data_quality.invalid_label_count > 0 ? (
            <p className="mt-0.5 text-xs text-warn-text tabular-nums">
              注：本次有 {data_quality.invalid_label_count} 条会话打标失败已隔离；evidence 实串通过率{' '}
              {pct(data_quality.evidence_valid_rate)}
            </p>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-4 text-sm">
          <button
            type="button"
            onClick={toggleTableView}
            className="text-ink-muted transition-colors hover:text-ink hover:underline"
          >
            {showTable ? '切换图表视图' : '全部表格视图'}
          </button>
          <Link href={`/jobs/${jobId}/map`} className="font-medium text-accent hover:underline">
            展开簇卡片地图 →
          </Link>
        </div>
      </header>

      {/* 44px 四问结构锚点条（无背景无下划线） */}
      <nav
        aria-label="报告四问锚点"
        className="flex h-11 flex-wrap items-center gap-8 border-b border-line"
      >
        {FOUR_QUESTIONS.map((q) => {
          const active = activeAnchor === q.num;
          return (
            <button
              key={q.num}
              type="button"
              onClick={() => scrollToSection(q.num, q.targetId)}
              className={`inline-flex items-baseline gap-2 text-sm transition-colors ${
                active ? 'font-semi text-ink' : 'text-ink-muted hover:text-ink'
              }`}
            >
              <span className="font-mono text-2xs text-ink-muted">{q.num}</span>
              <span>{q.label}</span>
            </button>
          );
        })}
      </nav>

      {/* 96px 横向 KPI 带（非卡片，1px 竖线分隔，40px 衬线 tabular） */}
      <section className="grid grid-cols-2 divide-x divide-line border-b border-line pb-6 md:grid-cols-4">
        <div className="pr-6">
          <div className="font-display text-3xl font-semi text-ink tabular-nums">
            {kpis.total_conversations.toLocaleString('zh-CN')}
          </div>
          <div className="mt-1.5 text-xs font-medium text-ink-muted">会话总数</div>
          <div className="mt-0.5 text-xs text-ink-muted">含未完成与单轮会话</div>
        </div>

        <div className="px-6">
          <div className="font-display text-3xl font-semi text-ink tabular-nums">
            {pct(kpis.success_rate)}
          </div>
          <div className="mt-1.5 text-xs font-medium text-ink-muted">成功率</div>
          <div className="mt-0.5 text-xs text-ink-muted">末轮回复直接解决请求，不含部分解决</div>
        </div>

        <div className="px-6">
          <div className="font-display text-3xl font-semi text-ink tabular-nums">
            {pct(kpis.failure_rate)}
          </div>
          <div className="mt-1.5 text-xs font-medium text-ink-muted">失败率</div>
          <div className="mt-0.5 text-xs text-ink-muted">含部分成功，按 0.5 权重计入</div>
        </div>

        <div className="pl-6">
          <div className="font-display text-3xl font-semi text-ink tabular-nums">
            {pct(kpis.dsat_rate)}
          </div>
          <div className="mt-1.5 text-xs font-medium text-ink-muted">不满信号率</div>
          <div className="mt-0.5 text-xs text-ink-muted">至少命中一类信号；同一会话可计入多类</div>
        </div>
      </section>

      {/* 01 在做什么：8 列 Treemap + 4 列键盘可达大类索引清单（高度对齐零裁切） */}
      <section
        id="sec-intent-map"
        style={{ scrollMarginTop: '100px' }}
        className="grid grid-cols-1 gap-8 border-b border-line pb-8 lg:grid-cols-12"
      >
        <div className="lg:col-span-8">
          <TreemapChart
            jobId={jobId}
            mapData={map}
            showTable={showTable}
            onToggleTable={toggleTableView}
            highlightedBin={highlightedBin}
            onHighlightBin={setHighlightedBin}
            focusedL2Id={focusedL2Id}
            zoomTarget={zoomTarget}
            onZoomChange={setZoomedL2Id}
          />
        </div>

        <aside className="lg:col-span-4 lg:pt-12">
          <div className="flex h-8 items-center justify-between text-xs text-ink-muted">
            <span>意图大类清单（单击展开，再点下钻）</span>
            <span className="tabular-nums">{map.level2.length} 类</span>
          </div>
          <div className="mt-1 max-h-[456px] divide-y divide-line overflow-y-auto border-y border-line">
            {map.level2.length === 0 ? (
              <div className="py-6 text-xs text-ink-muted">暂无大类分组</div>
            ) : (
              map.level2.map((g) => {
                const isZoomed = zoomedL2Id === g.id;
                return (
                  <button
                    key={g.id}
                    type="button"
                    onMouseEnter={() => setFocusedL2Id(g.id)}
                    onMouseLeave={() => setFocusedL2Id(null)}
                    onFocus={() => setFocusedL2Id(g.id)}
                    onBlur={() => setFocusedL2Id(null)}
                    onClick={() => handleCategoryRowClick(g.id, g.children.length > 0)}
                    className={`flex w-full items-center justify-between gap-3 px-2 py-2 text-left transition-colors focus-visible:bg-surface-selected focus-visible:outline-none ${
                      isZoomed ? 'bg-surface-selected' : 'hover:bg-surface-hover'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium text-ink">{g.label}</div>
                      <div className="mt-0.5 text-xs text-ink-muted tabular-nums">
                        {g.size.toLocaleString('zh-CN')} 条 · {g.children.length} 个细分簇
                      </div>
                    </div>
                    <div className="shrink-0 text-right text-xs tabular-nums">
                      <div className="font-medium text-ink">{pct(g.share)}</div>
                      <div className="text-ink-muted">失败 {pct(g.failure_rate)}</div>
                    </div>
                  </button>
                );
              })
            )}
            {map.other_size > 0 ? (
              <button
                type="button"
                onClick={() =>
                  router.push(`/jobs/${encodeURIComponent(jobId)}/clusters/__other__`)
                }
                className="flex w-full items-center justify-between gap-3 px-2 py-2 text-left transition-colors hover:bg-surface-hover"
              >
                <div className="min-w-0">
                  <div className="truncate text-sm text-ink-muted">其他（长尾折叠）</div>
                  <div className="mt-0.5 text-xs text-ink-muted tabular-nums">
                    {map.other_clusters.length} 个小簇
                  </div>
                </div>
                <div className="shrink-0 text-right text-xs text-ink-muted tabular-nums">
                  {pct(map.other_share)} · 失败 {pct(map.other_failure_rate)}
                </div>
              </button>
            ) : null}
          </div>
        </aside>
      </section>

      {/* 02 在哪失败：8 列 Heatmap + 4 列不满信号条 */}
      <section
        id="sec-failure-dist"
        style={{ scrollMarginTop: '100px' }}
        className="grid grid-cols-1 gap-8 border-b border-line pb-8 lg:grid-cols-12"
      >
        <div className="lg:col-span-8">
          <HeatmapChart
            jobId={jobId}
            heatmap={heatmap}
            showTable={showTable}
            onToggleTable={toggleTableView}
          />
        </div>
        <div className="lg:col-span-4">
          <SignalBarChart jobId={jobId} signals={signals} />
        </div>
      </section>

      {/* 03 / 04 出口（仅作导航入口，避免两套结论争焦点） */}
      <section
        id="sec-next-actions"
        style={{ scrollMarginTop: '100px' }}
        className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-6 text-sm"
      >
        <div className="flex flex-wrap items-center gap-6">
          <Link href={`/jobs/${jobId}/map`} className="font-medium text-accent hover:underline">
            03 按意图下钻簇详情与重命名合并 →
          </Link>
          <Link
            href={`/jobs/${jobId}/opportunities`}
            className="font-medium text-accent hover:underline"
          >
            03 机会排序与需求卡片 →
          </Link>
          <Link href={`/jobs/${jobId}/evals`} className="font-medium text-accent hover:underline">
            04 回归评测集工作台 →
          </Link>
        </div>
      </section>

      {/* 底部 40px 数据处理（脱敏说明条） */}
      <footer className="flex min-h-10 flex-wrap items-center justify-between gap-3 text-xs text-ink-muted tabular-nums">
        <div className="truncate">
          数据处理：{data_quality.row_total.toLocaleString('zh-CN')} 条原始记录 · 脱敏替换{' '}
          {redactions.total_hits.toLocaleString('zh-CN')} 处
          {redactions.rules
            .filter((r) => r.hit_count > 0)
            .slice(0, 5)
            .map((r) => ` · ${r.name} ${r.hit_count.toLocaleString('zh-CN')}`)
            .join('')}
        </div>
        <Link href="/settings" className="shrink-0 text-accent hover:underline">
          查看脱敏规则
        </Link>
      </footer>
    </div>
  );
}

export default function JobOverviewPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-[420px] items-center justify-center rounded-sm bg-surface-sunken text-xs text-ink-muted">
          正在绘制意图地图…
        </div>
      }
    >
      <JobOverviewContent />
    </Suspense>
  );
}
