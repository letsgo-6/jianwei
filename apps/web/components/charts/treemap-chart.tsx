'use client';

import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import echarts, { type ECElementEvent, type ECharts, type EChartsCoreOption } from './echarts-core';

import { EmptyBlock } from '@/components/primitives/empty-block';
import {
  FAILURE_BIN_LEGEND,
  failureRateBin,
  type JobMapResponse,
  type MapClusterCard,
  type MapLevel2Group,
} from '@/lib/api/insights';
import { Figure } from './figure';

interface TreemapChartProps {
  jobId: string;
  mapData: JobMapResponse;
  showTable: boolean;
  onToggleTable: () => void;
  highlightedBin: number | null;
  onHighlightBin: (binIdx: number | null) => void;
  focusedL2Id?: string | null;
  zoomTarget?: { clusterId: string; nonce: number } | null;
  onZoomChange?: (zoomedL2Id: string | null) => void;
}

interface TreeDataItem {
  id: string;
  name: string;
  value: number;
  clusterId: string;
  level: 1 | 2;
  share: number;
  failureRate: number;
  binIndex: number;
  itemStyle: { color: string };
  label: { color: string };
  children?: TreeDataItem[];
}

function buildTreemapNodes(mapData: JobMapResponse): {
  nodes: TreeDataItem[];
  mergedTailCount: number;
} {
  const l2List: MapLevel2Group[] = mapData.level2;
  const maxL2 = 15;
  const headL2 = l2List.slice(0, maxL2);
  const tailL2 = l2List.slice(maxL2);
  let mergedTailCount = tailL2.reduce((acc, g) => acc + g.children.length, 0);

  const nodes: TreeDataItem[] = headL2.map((group) => {
    const visibleChildren: MapClusterCard[] = [];
    let minorSize = 0;
    let minorFailWeighted = 0;

    for (const ch of group.children) {
      if (visibleChildren.length < 19 && ch.share >= 0.008) {
        visibleChildren.push(ch);
      } else {
        minorSize += ch.size;
        minorFailWeighted += ch.failure_rate * ch.size;
        mergedTailCount += 1;
      }
    }

    const childNodes: TreeDataItem[] = visibleChildren.map((ch) => {
      const bin = failureRateBin(ch.failure_rate);
      return {
        id: ch.id,
        name: ch.label,
        value: Math.max(1, ch.size),
        clusterId: ch.id,
        level: 1,
        share: ch.share,
        failureRate: ch.failure_rate,
        binIndex: bin.binIndex,
        itemStyle: { color: bin.color },
        label: { color: bin.textColor },
      };
    });

    if (minorSize > 0) {
      const avgFail = minorFailWeighted / minorSize;
      const minorShare =
        mapData.total_conversations > 0 ? minorSize / mapData.total_conversations : 0;
      const bin = failureRateBin(avgFail);
      childNodes.push({
        id: `${group.id}__minor`,
        name: '其他细分簇',
        value: minorSize,
        clusterId: group.id,
        level: 1,
        share: minorShare,
        failureRate: avgFail,
        binIndex: bin.binIndex,
        itemStyle: { color: '#D6D1C7' },
        label: { color: '#16181C' },
      });
    }

    const gBin = failureRateBin(group.failure_rate);
    return {
      id: group.id,
      name: group.label,
      value: Math.max(1, group.size),
      clusterId: group.id,
      level: 2,
      share: group.share,
      failureRate: group.failure_rate,
      binIndex: gBin.binIndex,
      itemStyle: { color: gBin.color },
      label: { color: gBin.textColor },
      children: childNodes.length > 0 ? childNodes : undefined,
    };
  });

  const extraOtherSize =
    mapData.other_size + tailL2.reduce((acc, g) => acc + g.size, 0);
  if (extraOtherSize > 0) {
    mergedTailCount += mapData.other_clusters.length;
    const avgFail = mapData.other_failure_rate;
    const share =
      mapData.total_conversations > 0 ? extraOtherSize / mapData.total_conversations : 0;
    nodes.push({
      id: '__other__',
      name: '其他',
      value: extraOtherSize,
      clusterId: '__other__',
      level: 1,
      share,
      failureRate: avgFail,
      binIndex: failureRateBin(avgFail).binIndex,
      itemStyle: { color: '#D6D1C7' },
      label: { color: '#16181C' },
    });
  }

  return { nodes, mergedTailCount };
}

function buildBreadcrumbOption(show: boolean) {
  return {
    show,
    emptyItemWidth: 0,
    height: 24,
    bottom: 0,
    left: 0,
    itemStyle: {
      color: '#F3F1EB',
      borderColor: '#E4E1DA',
      borderWidth: 1,
      textStyle: { color: '#6B6862', fontSize: 11 },
    },
  };
}

/** 意图地图 Treemap（04 §6.1：逐节点上色、根视图隐藏空面包屑、可选轻量无障碍纹理与左右联动）。 */
export function TreemapChart({
  jobId,
  mapData,
  showTable,
  onToggleTable,
  highlightedBin,
  onHighlightBin,
  focusedL2Id,
  zoomTarget,
  onZoomChange,
}: TreemapChartProps) {
  const router = useRouter();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<ECharts | null>(null);
  const zoomedRef = useRef(false);
  const [renderError, setRenderError] = useState(false);
  const [zoomed, setZoomed] = useState(false);
  const [decalEnabled, setDecalEnabled] = useState(false);

  const { nodes, mergedTailCount } = useMemo(() => buildTreemapNodes(mapData), [mapData]);
  const hasData = nodes.length > 0;

  const syncZoomState = useCallback(
    (nextZoomed: boolean, l2ClusterId: string | null = null) => {
      zoomedRef.current = nextZoomed;
      setZoomed(nextZoomed);
      onZoomChange?.(nextZoomed ? l2ClusterId : null);
      const chart = chartRef.current;
      if (chart && !chart.isDisposed()) {
        chart.setOption({
          series: [
            {
              height: nextZoomed ? 392 : 420,
              bottom: nextZoomed ? 28 : 0,
              breadcrumb: buildBreadcrumbOption(nextZoomed),
            },
          ],
        });
      }
    },
    [onZoomChange],
  );

  useEffect(() => {
    if (!hasData || showTable || renderError || !containerRef.current) {
      return;
    }

    const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    zoomedRef.current = false;
    setZoomed(false);
    onZoomChange?.(null);

    const handleError = () => {
      setRenderError(true);
    };
    chart.on('error', handleError);

    const handleClick = (params: ECElementEvent) => {
      const raw = params as unknown as {
        selfType?: string;
        data?: Partial<TreeDataItem>;
        treePathInfo?: Array<{ name?: string; dataIndex?: number }>;
      };
      // 点击面包屑返回根视图（绝不误跳转，且彻底同步 zoomedRef）
      if (raw.selfType === 'breadcrumb' || !raw.data) {
        if (!raw.treePathInfo || raw.treePathInfo.length <= 1) {
          syncZoomState(false, null);
        }
        return;
      }
      const data = raw.data;
      if (!data.clusterId) return;

      if (data.level === 2 && data.children && data.children.length > 0 && !zoomedRef.current) {
        syncZoomState(true, data.clusterId);
        return;
      }
      router.push(
        `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(data.clusterId)}`,
      );
    };

    const handleMouseOver = (params: ECElementEvent) => {
      const data = params.data as Partial<TreeDataItem> | undefined;
      if (data?.binIndex != null) {
        onHighlightBin(data.binIndex);
      }
    };

    const handleMouseOut = () => {
      onHighlightBin(null);
    };

    const handleZoom = () => {
      try {
        const opt = chart.getOption() as {
          series?: Array<{ data?: TreeDataItem[] }>;
        };
        void opt;
      } catch {
        // 忽略读取异常
      }
    };

    chart.on('click', handleClick);
    chart.on('mouseover', handleMouseOver);
    chart.on('mouseout', handleMouseOut);
    chart.on('treemapzoom', handleZoom);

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
          const p = params as { data?: Partial<TreeDataItem>; name?: string };
          const d = p.data;
          if (!d) return p.name ?? '';
          const pct = ((d.share ?? 0) * 100).toFixed(1);
          const failPct = ((d.failureRate ?? 0) * 100).toFixed(1);
          return [
            `<div style="font-weight:600;margin-bottom:2px">${d.name}</div>`,
            `会话数：${(d.value ?? 0).toLocaleString('zh-CN')} 条（占比 ${pct}%）`,
            `失败率：${failPct}%`,
            `<div style="color:#E9E4D9;margin-top:4px;font-size:11px">${
              d.level === 2 && d.children?.length
                ? '点击展开子簇 · 再次点击看详情'
                : '点击进入簇详情'
            }</div>`,
          ].join('<br/>');
        },
      },
      aria: decalEnabled
        ? {
            enabled: true,
            decal: {
              show: true,
              decals: [
                {
                  symbol: 'rect',
                  dashArrayX: [1, 0],
                  dashArrayY: [2, 8],
                  rotation: Math.PI / 4,
                  color: 'rgba(22, 24, 28, 0.08)',
                },
              ],
            },
          }
        : { enabled: true, decal: { show: false } },
      series: [
        {
          type: 'treemap',
          width: '100%',
          height: 420,
          left: 0,
          right: 0,
          top: 0,
          bottom: 0,
          roam: false,
          nodeClick: 'zoomToNode',
          leafDepth: 1,
          squareRatio: 1.2,
          breadcrumb: buildBreadcrumbOption(false),
          levels: [
            { itemStyle: { borderColor: '#FAF9F6', borderWidth: 2, gapWidth: 2 } },
            { itemStyle: { borderColor: '#FAF9F6', borderWidth: 1, gapWidth: 1 } },
          ],
          label: {
            show: true,
            position: 'insideTopLeft',
            padding: [8, 10],
            overflow: 'truncate',
            fontSize: 12,
            lineHeight: 16,
            formatter: (params: unknown) => {
              const p = params as { name: string; data?: Partial<TreeDataItem> };
              const share = ((p.data?.share ?? 0) * 100).toFixed(1);
              return `${p.name}\n${share}%`;
            },
          },
          upperLabel: { show: false },
          emphasis: {
            itemStyle: { borderColor: '#16181C', borderWidth: 2 },
            label: { fontWeight: 600 },
          },
          data: nodes,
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
      chart.off('mouseover', handleMouseOver);
      chart.off('mouseout', handleMouseOut);
      chart.off('treemapzoom', handleZoom);
      chart.off('error', handleError);
      try {
        if (!chart.isDisposed()) chart.dispose();
      } catch {
        // 忽略卸载竞态导致的销毁异常
      }
      chartRef.current = null;
    };
  }, [decalEnabled, hasData, jobId, nodes, onHighlightBin, onZoomChange, renderError, router, showTable, syncZoomState]);

  const resetRoot = useCallback(() => {
    syncZoomState(false, null);
    if (chartRef.current && !chartRef.current.isDisposed()) {
      chartRef.current.dispatchAction({ type: 'treemapRootToNode', seriesIndex: 0 });
    }
  }, [syncZoomState]);

  // 响应右侧大类清单点击，统一左右下钻心智
  useEffect(() => {
    if (!zoomTarget || !chartRef.current || chartRef.current.isDisposed()) return;
    const targetNode = nodes.find((n) => n.clusterId === zoomTarget.clusterId);
    if (!targetNode) return;
    if (targetNode.children && targetNode.children.length > 0) {
      syncZoomState(true, targetNode.clusterId);
      chartRef.current.dispatchAction({
        type: 'treemapZoomToNode',
        seriesIndex: 0,
        targetNodeId: targetNode.id,
      });
    }
  }, [nodes, syncZoomState, zoomTarget]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && zoomed) {
        resetRoot();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [resetRoot, zoomed]);

  useEffect(() => {
    if (!focusedL2Id || !chartRef.current || chartRef.current.isDisposed()) return;
    const targetNode = nodes.find((n) => n.clusterId === focusedL2Id);
    if (targetNode) {
      chartRef.current.dispatchAction({
        type: 'highlight',
        seriesIndex: 0,
        name: targetNode.name,
      });
      return () => {
        if (chartRef.current && !chartRef.current.isDisposed()) {
          chartRef.current.dispatchAction({
            type: 'downplay',
            seriesIndex: 0,
            name: targetNode.name,
          });
        }
      };
    }
  }, [focusedL2Id, nodes]);

  if (!hasData) {
    return (
      <Figure title="意图地图" subtitle="面积 = 会话占比 · 颜色 = 失败率">
        <div className="rounded-sm bg-surface-sunken p-6">
          <EmptyBlock
            title="聚类没有产出可读的簇"
            description="通常是样本过少或文本高度重复，导致密度聚类未能细分。你可以前往地图查看长尾或换一批日志重试。"
          />
        </div>
      </Figure>
    );
  }

  return (
    <Figure
      title="意图地图"
      subtitle="按失败率着色 · 点击下钻"
      actions={
        <>
          {zoomed && !showTable && !renderError ? (
            <button
              type="button"
              onClick={resetRoot}
              className="text-xs text-accent hover:underline"
            >
              返回全部
            </button>
          ) : null}
          {!showTable && !renderError ? (
            <button
              type="button"
              onClick={() => setDecalEnabled((prev) => !prev)}
              className="text-xs text-ink-muted hover:text-ink hover:underline"
            >
              {decalEnabled ? '关闭纹理' : '色觉纹理'}
            </button>
          ) : null}
          <button
            type="button"
            onClick={onToggleTable}
            className="text-xs text-ink-muted hover:text-ink hover:underline"
          >
            {showTable ? '图形视图' : '表格视图'}
          </button>
        </>
      }
      legend={
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
          <div className="flex flex-wrap items-center gap-3">
            <span>失败率</span>
            {FAILURE_BIN_LEGEND.map((item) => (
              <span
                key={item.binIndex}
                className={`inline-flex items-center gap-1.5 px-1 transition-colors ${
                  highlightedBin != null && highlightedBin !== item.binIndex
                    ? 'text-ink-disabled'
                    : 'text-ink-muted'
                }`}
              >
                <span
                  className="inline-block h-3 w-3 rounded-xs border border-line"
                  style={{ backgroundColor: item.color }}
                  aria-hidden="true"
                />
                <span className="tabular-nums">{item.label}</span>
              </span>
            ))}
          </div>
          {mergedTailCount > 0 ? (
            <span className="tabular-nums">含 {mergedTailCount} 个长尾子簇收拢于「其他」</span>
          ) : null}
        </div>
      }
    >
      {renderError ? (
        <div className="mb-3 flex items-center justify-between rounded-sm border border-warn bg-warn-wash px-4 py-2 text-xs text-warn-text">
          <span>图表没能正常渲染，已自动切换为无障碍明细表格视图。</span>
        </div>
      ) : null}

      {showTable || renderError ? (
        <div
          key="treemap-table-view"
          className="max-h-[420px] overflow-auto rounded-sm border border-line bg-surface"
        >
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                <th className="px-4 font-medium">意图大类 / 簇</th>
                <th className="px-4 text-right font-medium">会话数</th>
                <th className="px-4 text-right font-medium">占比</th>
                <th className="px-4 text-right font-medium">失败率</th>
              </tr>
            </thead>
            <tbody>
              {mapData.level2.flatMap((group) =>
                group.children.map((ch) => (
                  <tr
                    key={ch.id}
                    onClick={() =>
                      router.push(
                        `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(ch.id)}`,
                      )
                    }
                    className="h-11 cursor-pointer border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                  >
                    <td className="px-4">
                      <span className="text-ink-muted">{group.label} / </span>
                      <span className="font-medium text-ink">{ch.label}</span>
                    </td>
                    <td className="px-4 text-right text-ink tabular-nums">
                      {ch.size.toLocaleString('zh-CN')}
                    </td>
                    <td className="px-4 text-right text-ink-muted tabular-nums">
                      {(ch.share * 100).toFixed(1)}%
                    </td>
                    <td className="px-4 text-right font-medium text-ink tabular-nums">
                      {(ch.failure_rate * 100).toFixed(1)}%
                    </td>
                  </tr>
                )),
              )}
              {mapData.other_size > 0 ? (
                <tr
                  onClick={() =>
                    router.push(`/jobs/${encodeURIComponent(jobId)}/clusters/__other__`)
                  }
                  className="h-11 cursor-pointer border-b border-line text-sm last:border-b-0 hover:bg-surface-hover"
                >
                  <td className="px-4 text-ink-muted">
                    其他（{mapData.other_clusters.length} 个长尾簇）
                  </td>
                  <td className="px-4 text-right text-ink tabular-nums">
                    {mapData.other_size.toLocaleString('zh-CN')}
                  </td>
                  <td className="px-4 text-right text-ink-muted tabular-nums">
                    {(mapData.other_share * 100).toFixed(1)}%
                  </td>
                  <td className="px-4 text-right text-ink tabular-nums">
                    {(mapData.other_failure_rate * 100).toFixed(1)}%
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      ) : (
        <div key="treemap-chart-view" className="h-[420px] w-full">
          <div
            ref={containerRef}
            className="h-[420px] w-full"
            aria-label="意图地图 Treemap"
          />
        </div>
      )}
    </Figure>
  );
}
