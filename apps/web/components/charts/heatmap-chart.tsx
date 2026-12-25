'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useRef, useState } from 'react';
import echarts, { type ECElementEvent, type EChartsCoreOption } from './echarts-core';

import { EmptyBlock } from '@/components/primitives/empty-block';
import { computeHeatmapBins, type JobHeatmapResponse } from '@/lib/api/insights';
import { Figure } from './figure';

interface HeatmapChartProps {
  jobId: string;
  heatmap: JobHeatmapResponse;
  showTable: boolean;
  onToggleTable: () => void;
}

/** 失败分布热力图（04 §6.2：6 类失败 × 意图大类，0 值渲染 #F5F3EE，点击单元格直达失败会话）。 */
export function HeatmapChart({
  jobId,
  heatmap,
  showTable,
  onToggleTable,
}: HeatmapChartProps) {
  const router = useRouter();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [renderError, setRenderError] = useState(false);

  const bins = useMemo(() => computeHeatmapBins(heatmap.matrix), [heatmap.matrix]);
  const hasColumns = heatmap.x.length > 0 && heatmap.y_labels.length > 0;

  const cells = useMemo(() => {
    const out: { value: [number, number, number]; label: { color: string } }[] = [];
    for (let y = 0; y < heatmap.y_labels.length; y++) {
      const row = heatmap.matrix[y] ?? [];
      for (let x = 0; x < heatmap.x.length; x++) {
        const val = row[x] ?? 0;
        const matched =
          val > 0
            ? bins.find(
                (b) => val >= (b.min ?? 1) && val <= (b.max ?? Number.MAX_SAFE_INTEGER),
              )
            : undefined;
        out.push({
          value: [x, y, val],
          label: { color: matched?.textColor ?? '#16181C' },
        });
      }
    }
    return out;
  }, [bins, heatmap.matrix, heatmap.x.length, heatmap.y_labels.length]);

  useEffect(() => {
    if (!hasColumns || showTable || renderError || !containerRef.current) {
      return;
    }

    const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' });

    const handleError = () => setRenderError(true);
    chart.on('error', handleError);

    const handleClick = (params: ECElementEvent) => {
      if (!Array.isArray(params.value)) return;
      const [xIdx, yIdx, val] = params.value as [number, number, number];
      const clusterId = heatmap.x_cluster_ids[xIdx];
      const failCode = heatmap.y_codes[yIdx];
      if (!clusterId) return;
      if (val > 0 && failCode) {
        router.push(
          `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(clusterId)}?outcome=${encodeURIComponent('失败')}&failure_type=${encodeURIComponent(failCode)}`,
        );
      } else {
        router.push(
          `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(clusterId)}`,
        );
      }
    };
    chart.on('click', handleClick);

    const pieceList = [
      { value: 0, color: '#F5F3EE' },
      ...bins.map((b) => ({
        gte: b.gte,
        lte: b.lte,
        color: b.color,
      })),
    ];

    const option: EChartsCoreOption = {
      animation: true,
      animationDuration: 150,
      animationEasing: 'cubicOut',
      tooltip: {
        backgroundColor: '#16181C',
        borderWidth: 0,
        padding: [8, 12],
        textStyle: { color: '#FAF9F6', fontSize: 12 },
        formatter: (params: unknown) => {
          const p = params as { value?: [number, number, number] };
          if (!p.value) return '';
          const [xIdx, yIdx, cnt] = p.value;
          const xName = heatmap.x[xIdx] ?? '';
          const xSize = heatmap.x_sizes[xIdx] ?? 0;
          const yName = heatmap.y_labels[yIdx] ?? '';
          const pct = xSize > 0 ? ((cnt / xSize) * 100).toFixed(1) : '0.0';
          return [
            `<div style="font-weight:600;margin-bottom:2px">${xName}</div>`,
            `失败类型：${yName}`,
            `失败会话：${cnt.toLocaleString('zh-CN')} 条（占该大类 ${pct}%）`,
            cnt > 0
              ? '<div style="color:#E9E4D9;margin-top:4px;font-size:11px">点击查看此类失败会话</div>'
              : '',
          ]
            .filter(Boolean)
            .join('<br/>');
        },
      },
      grid: { left: 104, right: 16, top: 12, bottom: heatmap.x.length > 8 ? 82 : 52 },
      xAxis: {
        type: 'category',
        data: heatmap.x,
        splitArea: { show: false },
        axisLine: { lineStyle: { color: '#E4E1DA' } },
        axisTick: { show: false },
        axisLabel: {
          interval: 0,
          fontSize: 11,
          color: '#6B6862',
          width: 76,
          overflow: 'truncate',
          rotate: heatmap.x.length > 8 ? 28 : 0,
        },
      },
      yAxis: {
        type: 'category',
        data: heatmap.y_labels,
        inverse: true,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { fontSize: 12, color: '#16181C' },
      },
      visualMap: {
        show: false,
        type: 'piecewise',
        dimension: 2,
        seriesIndex: 0,
        pieces: pieceList,
      },
      series: [
        {
          type: 'heatmap',
          data: cells,
          itemStyle: { borderColor: '#FAF9F6', borderWidth: 2, borderRadius: 2 },
          label: {
            show: true,
            fontSize: 11,
            formatter: (params: unknown) => {
              const p = params as { value?: [number, number, number] };
              const val = p.value?.[2] ?? 0;
              return val > 0 ? val.toLocaleString('zh-CN') : '';
            },
          },
          emphasis: { itemStyle: { borderColor: '#16181C', borderWidth: 2 } },
        },
      ],
    };

    try {
      chart.setOption(option);
    } catch {
      setRenderError(true);
    }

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
      chart.off('error', handleError);
      try {
        if (!chart.isDisposed()) chart.dispose();
      } catch {
        // 忽略卸载竞态导致的销毁异常
      }
    };
  }, [bins, cells, hasColumns, heatmap, jobId, renderError, router, showTable]);

  if (!hasColumns) {
    return (
      <Figure title="失败分布" subtitle="6 类失败 × 意图大类">
        <div className="rounded-sm bg-surface-sunken p-6">
          <EmptyBlock
            title="暂无可分布统计的意图大类"
            description="完成聚类与二级聚合后，此处将展示各类失败问题在意图大类上的集中位置。"
          />
        </div>
      </Figure>
    );
  }

  return (
    <Figure
      title="失败分布"
      subtitle={`合计 ${heatmap.total_failures.toLocaleString('zh-CN')} 次失败归因 · 点击单元格下钻`}
      actions={
        <button
          type="button"
          onClick={onToggleTable}
          className="text-xs text-ink-muted hover:text-ink hover:underline"
        >
          {showTable ? '图形视图' : '表格视图'}
        </button>
      }
      legend={
        <div className="space-y-2 text-xs text-ink-muted">
          <div className="flex flex-wrap items-center gap-3">
            <span>失败数区间</span>
            <span className="inline-flex items-center gap-1.5">
              <span
                className="inline-block h-3 w-3 rounded-xs border border-line bg-surface-sunken"
                aria-hidden="true"
              />
              <span>0</span>
            </span>
            {bins.map((b, idx) => (
              <span key={idx} className="inline-flex items-center gap-1.5 tabular-nums">
                <span
                  className="inline-block h-3 w-3 rounded-xs border border-line"
                  style={{ backgroundColor: b.color }}
                  aria-hidden="true"
                />
                <span>{b.label}</span>
              </span>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 tabular-nums">
            <span>大类合计：</span>
            {heatmap.x.map((name, idx) => (
              <span key={heatmap.x_cluster_ids[idx] ?? name}>
                {name} {heatmap.x_totals[idx] ?? 0}
              </span>
            ))}
          </div>
        </div>
      }
    >
      {showTable || renderError ? (
        <div
          key="heatmap-table-view"
          className="overflow-x-auto rounded-sm border border-line bg-surface"
        >
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="h-10 border-b border-line bg-surface-sunken text-xs font-medium text-ink-muted">
                <th className="px-3 font-medium">失败类型 \ 大类</th>
                {heatmap.x.map((col, idx) => (
                  <th key={heatmap.x_cluster_ids[idx] ?? col} className="px-3 text-right font-medium">
                    {col}
                  </th>
                ))}
                <th className="px-3 text-right font-medium">行合计</th>
              </tr>
            </thead>
            <tbody>
              {heatmap.y_labels.map((label, rIdx) => (
                <tr key={heatmap.y_codes[rIdx] ?? label} className="h-10 border-b border-line text-sm">
                  <td className="px-3 font-medium text-ink">{label}</td>
                  {heatmap.x.map((_, cIdx) => {
                    const cnt = heatmap.matrix[rIdx]?.[cIdx] ?? 0;
                    const cid = heatmap.x_cluster_ids[cIdx];
                    const code = heatmap.y_codes[rIdx];
                    return (
                      <td
                        key={`${rIdx}-${cIdx}`}
                        onClick={() => {
                          if (cid && cnt > 0) {
                            router.push(
                              `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(cid)}?outcome=${encodeURIComponent('失败')}&failure_type=${encodeURIComponent(code)}`,
                            );
                          }
                        }}
                        className={`px-3 text-right tabular-nums ${
                          cnt > 0
                            ? 'cursor-pointer text-ink hover:bg-surface-hover hover:underline'
                            : 'text-ink-muted'
                        }`}
                      >
                        {cnt}
                      </td>
                    );
                  })}
                  <td className="px-3 text-right font-medium text-ink tabular-nums">
                    {heatmap.y_totals[rIdx] ?? 0}
                  </td>
                </tr>
              ))}
              <tr className="h-10 bg-surface-sunken text-xs font-medium text-ink">
                <td className="px-3">列合计</td>
                {heatmap.x_totals.map((tot, idx) => (
                  <td key={idx} className="px-3 text-right tabular-nums">
                    {tot}
                  </td>
                ))}
                <td className="px-3 text-right tabular-nums">{heatmap.total_failures}</td>
              </tr>
            </tbody>
          </table>
        </div>
      ) : (
        <div key="heatmap-chart-view" className="h-[320px] w-full">
          <div
            ref={containerRef}
            className="h-[320px] w-full"
            aria-label="失败分布热力图"
          />
        </div>
      )}
    </Figure>
  );
}
