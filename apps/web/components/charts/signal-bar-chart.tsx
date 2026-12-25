'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useRef } from 'react';
import echarts, { type ECElementEvent, type EChartsCoreOption } from './echarts-core';

import { EmptyBlock } from '@/components/primitives/empty-block';
import type { OverviewSignalItem } from '@/lib/api/insights';
import { Figure } from './figure';

interface SignalBarChartProps {
  jobId: string;
  signals: OverviewSignalItem[];
}

/** 不满信号水平条形图（04 §6.3：ECharts 单色深墨蓝条 + DOM Top 意图副行）。 */
export function SignalBarChart({ jobId, signals }: SignalBarChartProps) {
  const router = useRouter();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const top5 = useMemo(() => signals.slice(0, 5), [signals]);
  const hasData = top5.length > 0;

  useEffect(() => {
    if (!hasData || !containerRef.current) return;

    const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' });

    const handleClick = (params: ECElementEvent) => {
      const idx = params.dataIndex;
      const item = top5[idx];
      if (!item) return;
      router.push(
        `/jobs/${encodeURIComponent(jobId)}/map?signal=${encodeURIComponent(item.signal)}`,
      );
    };
    chart.on('click', handleClick);

    const option: EChartsCoreOption = {
      animation: true,
      animationDuration: 180,
      animationEasing: 'cubicOut',
      tooltip: {
        backgroundColor: '#16181C',
        borderWidth: 0,
        padding: [8, 12],
        textStyle: { color: '#FAF9F6', fontSize: 12 },
        formatter: (params: unknown) => {
          const p = params as { dataIndex?: number };
          const item = top5[p.dataIndex ?? 0];
          if (!item) return '';
          const topList = item.top_clusters
            .map((c) => `${c.cluster_label} (${c.count})`)
            .join('、');
          return [
            `<div style="font-weight:600;margin-bottom:2px">${item.signal}</div>`,
            `命中会话：${item.count.toLocaleString('zh-CN')} 条（占比 ${(item.share_of_total * 100).toFixed(1)}%）`,
            topList ? `主要归属：${topList}` : '',
            '<div style="color:#E9E4D9;margin-top:4px;font-size:11px">点击筛选关联意图簇</div>',
          ]
            .filter(Boolean)
            .join('<br/>');
        },
      },
      grid: { left: 96, right: 56, top: 8, bottom: 8 },
      xAxis: {
        type: 'value',
        show: false,
        max: (val: { max: number }) => Math.max(1, Math.ceil(val.max * 1.18)),
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: top5.map((s) => s.signal),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          fontSize: 13,
          color: '#16181C',
          width: 88,
          overflow: 'truncate',
        },
      },
      series: [
        {
          type: 'bar',
          barWidth: 10,
          barCategoryGap: '56%',
          itemStyle: { color: '#1B3A56', borderRadius: [0, 2, 2, 0] },
          data: top5.map((s) => s.count),
          label: {
            show: true,
            position: 'right',
            distance: 8,
            fontSize: 12,
            color: '#6B6862',
            formatter: (params: unknown) => {
              const p = params as { value?: number };
              return (p.value ?? 0).toLocaleString('zh-CN');
            },
          },
          emphasis: { itemStyle: { color: '#2A5478' } },
        },
      ],
    };

    chart.setOption(option);

    let rafId: number | null = null;
    const observer = new ResizeObserver(() => {
      if (rafId !== null) return;
      rafId = window.requestAnimationFrame(() => {
        rafId = null;
        if (!chart.isDisposed()) {
          chart.resize();
        }
      });
    });
    observer.observe(containerRef.current);

    return () => {
      if (rafId !== null) window.cancelAnimationFrame(rafId);
      observer.disconnect();
      chart.off('click', handleClick);
      try {
        if (!chart.isDisposed()) chart.dispose();
      } catch {
        // 忽略卸载竞态导致的销毁异常
      }
    };
  }, [hasData, jobId, router, top5]);

  if (!hasData) {
    return (
      <Figure title="不满信号" subtitle="前 5 类高频负向信号">
        <div className="rounded-sm bg-surface-sunken p-6">
          <EmptyBlock
            title="本批次未检测到显式不满信号"
            description="用户未触发转人工、明确投诉、重复提问或负面情绪等信号。"
          />
        </div>
      </Figure>
    );
  }

  return (
    <Figure title="不满信号" subtitle="点击条形筛选关联意图">
      <div className="space-y-3">
        <div
          ref={containerRef}
          style={{ height: `${Math.max(180, top5.length * 48)}px` }}
          className="w-full"
          aria-label="不满信号条形图"
        />
        <ul className="divide-y divide-line border-t border-line pt-1 text-xs">
          {top5.map((item) => {
            const topCluster = item.top_clusters[0];
            return (
              <li key={item.signal}>
                <button
                  type="button"
                  onClick={() =>
                    router.push(
                      `/jobs/${encodeURIComponent(jobId)}/map?signal=${encodeURIComponent(item.signal)}`,
                    )
                  }
                  className="flex w-full items-center justify-between gap-2 py-2 text-left transition-colors hover:bg-surface-hover"
                >
                  <span className="truncate text-ink-muted">
                    {item.signal} · Top 意图：
                    <span className="font-medium text-ink">
                      {topCluster ? topCluster.cluster_label : '多簇分散'}
                    </span>
                  </span>
                  <span className="shrink-0 text-ink-muted tabular-nums">
                    {topCluster ? `${topCluster.count} 条` : `${item.count} 条`}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </Figure>
  );
}
