'use client';

import * as echarts from 'echarts/core';
import { BarChart, HeatmapChart, TreemapChart } from 'echarts/charts';
import {
  AriaComponent,
  GridComponent,
  TooltipComponent,
  VisualMapComponent,
  VisualMapPiecewiseComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

// 仅按需注册见微实际使用的图表与组件，避免全量打包 echarts 导致 /overview 膨胀
echarts.use([
  TreemapChart,
  HeatmapChart,
  BarChart,
  TooltipComponent,
  GridComponent,
  VisualMapComponent,
  VisualMapPiecewiseComponent,
  AriaComponent,
  CanvasRenderer,
]);

export default echarts;
export type { ECElementEvent, ECharts, EChartsCoreOption } from 'echarts/core';
