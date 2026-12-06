import { apiFetch } from './client';
import type { ClusterNodeRead } from './clusters';

export const FAILURE_TYPE_LABELS: Record<string, string> = {
  'F-HAL': '模型幻觉',
  'F-OFF': '答非所问/敷衍',
  'F-INT': '意图误判',
  'F-KNO': '知识缺失',
  'F-TOOL': '工具调用失败',
  'F-REF': '拒答/无权',
};

export interface OverviewTotals {
  conversations: number;
  effective_conversations: number;
  labeled: number;
  failed_tasks: number;
  l2_count: number;
  l1_count: number;
}

export interface OverviewKpis {
  total_conversations: number;
  success_rate: number;
  partial_rate: number;
  failure_rate: number;
  unknown_rate: number;
  dsat_rate: number;
}

export interface SignalClusterRef {
  cluster_id: string;
  cluster_label: string;
  count: number;
}

export interface OverviewSignalItem {
  signal: string;
  count: number;
  share_of_total: number;
  share_of_dsat: number;
  top_clusters: SignalClusterRef[];
}

export interface OverviewRedactionRule {
  rule_id: string;
  name: string;
  placeholder: string;
  hit_count: number;
}

export interface OverviewRedactions {
  total_hits: number;
  rules: OverviewRedactionRule[];
}

export interface OverviewDataQuality {
  row_total: number;
  row_skipped: number;
  skip_reasons: Record<string, number>;
  invalid_label_count: number;
  evidence_valid_rate: number;
}

export interface JobHeatmapResponse {
  job_id: string;
  x: string[];
  x_cluster_ids: string[];
  x_sizes: number[];
  y_codes: string[];
  y_labels: string[];
  matrix: number[][];
  x_totals: number[];
  y_totals: number[];
  total_failures: number;
}

export interface MapClusterCard {
  id: string;
  parent_id: string | null;
  label: string;
  description: string;
  size: number;
  effective_size: number;
  share: number;
  failure_rate: number;
  dsat_rate: number;
  signal_breakdown: Record<string, number>;
  failure_breakdown: Record<string, number>;
  sample_summaries: string[];
  is_other: boolean;
  is_outlier: boolean;
}

export interface MapLevel2Group {
  id: string;
  label: string;
  description: string;
  size: number;
  effective_size: number;
  share: number;
  failure_rate: number;
  dsat_rate: number;
  children: MapClusterCard[];
}

export interface JobMapResponse {
  job_id: string;
  headline: string;
  total_conversations: number;
  total_effective_conversations: number;
  active_signal: string | null;
  level2: MapLevel2Group[];
  other_clusters: MapClusterCard[];
  other_size: number;
  other_share: number;
  other_failure_rate: number;
}

export interface JobOverviewResponse {
  job_id: string;
  job_name: string;
  dataset_name: string;
  finished_at: string | null;
  totals: OverviewTotals;
  kpis: OverviewKpis;
  signals: OverviewSignalItem[];
  redactions: OverviewRedactions;
  data_quality: OverviewDataQuality;
  map: JobMapResponse;
  heatmap: JobHeatmapResponse;
}

export interface ClusterConversationItem {
  conversation_id: string;
  source_id: string;
  turn_count: number;
  task_summary: string;
  domain: string;
  outcome: string;
  failure_types: string[];
  signals: string[];
  evidence: string;
  confidence: number;
  membership_prob: number;
  is_outlier: boolean;
}

export interface ClusterConversationListResponse {
  job_id: string;
  cluster_id: string;
  items: ClusterConversationItem[];
  total: number;
  page: number;
  size: number;
}

export interface ClusterConversationsQuery {
  page?: number;
  size?: number;
  outcome?: string;
  failure_type?: string;
  signal?: string;
  has_signal?: boolean;
  q?: string;
}

export interface ConversationMessageRead {
  id: string;
  role: string;
  content: string;
  turn: number;
  created_at: string;
}

export interface ConversationLabelRead {
  task_summary: string;
  domain: string;
  outcome: string;
  failure_types: string[];
  signals: string[];
  evidence: string;
  evidence_message_id: string | null;
  evidence_start: number | null;
  evidence_end: number | null;
  evidence_valid: boolean;
  confidence: number;
  prompt_version: string;
}

export interface ConversationClusterRef {
  cluster_id: string;
  label: string;
  parent_id: string | null;
  parent_label: string | null;
  size: number;
  share: number;
  failure_rate: number;
}

export interface ConversationDetailResponse {
  conversation_id: string;
  dataset_id: string;
  source_id: string;
  job_id: string | null;
  started_at: string | null;
  turn_count: number;
  truncated: boolean;
  messages: ConversationMessageRead[];
  label: ConversationLabelRead | null;
  cluster: ConversationClusterRef | null;
  redactions: OverviewRedactionRule[];
  prev_conversation_id: string | null;
  next_conversation_id: string | null;
}

export async function getJobOverview(jobId: string): Promise<JobOverviewResponse> {
  return apiFetch<JobOverviewResponse>(`/jobs/${encodeURIComponent(jobId)}/overview`);
}

export async function getJobMap(jobId: string, signal?: string | null): Promise<JobMapResponse> {
  const qs = signal ? `?signal=${encodeURIComponent(signal)}` : '';
  return apiFetch<JobMapResponse>(`/jobs/${encodeURIComponent(jobId)}/map${qs}`);
}

export async function getJobHeatmap(jobId: string): Promise<JobHeatmapResponse> {
  return apiFetch<JobHeatmapResponse>(`/jobs/${encodeURIComponent(jobId)}/heatmap`);
}

export async function listClusterConversations(
  jobId: string,
  clusterId: string,
  params: ClusterConversationsQuery = {},
): Promise<ClusterConversationListResponse> {
  const sp = new URLSearchParams();
  if (params.page) sp.set('page', String(params.page));
  if (params.size) sp.set('size', String(params.size));
  if (params.outcome) sp.set('outcome', params.outcome);
  if (params.failure_type) sp.set('failure_type', params.failure_type);
  if (params.signal) sp.set('signal', params.signal);
  if (params.has_signal) sp.set('has_signal', 'true');
  if (params.q) sp.set('q', params.q);
  const qs = sp.toString() ? `?${sp.toString()}` : '';
  return apiFetch<ClusterConversationListResponse>(
    `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(clusterId)}/conversations${qs}`,
  );
}

export async function getConversationDetail(
  conversationId: string,
  options?: { jobId?: string | null; clusterId?: string | null },
): Promise<ConversationDetailResponse> {
  const sp = new URLSearchParams();
  if (options?.jobId) sp.set('job_id', options.jobId);
  if (options?.clusterId) sp.set('cluster_id', options.clusterId);
  const qs = sp.toString() ? `?${sp.toString()}` : '';
  return apiFetch<ConversationDetailResponse>(
    `/conversations/${encodeURIComponent(conversationId)}${qs}`,
  );
}

export interface FailureBinSpec {
  binIndex: number;
  color: string;
  textColor: string;
  bgClass: string;
  label: string;
}

export const FAILURE_BIN_LEGEND: FailureBinSpec[] = [
  { binIndex: 0, color: '#E9E4D9', textColor: '#16181C', bgClass: 'bg-seq-1', label: '<5%' },
  { binIndex: 1, color: '#DCC9A6', textColor: '#16181C', bgClass: 'bg-seq-2', label: '5–15%' },
  { binIndex: 2, color: '#C79A6B', textColor: '#16181C', bgClass: 'bg-seq-3', label: '15–30%' },
  { binIndex: 3, color: '#B0603C', textColor: '#FAF9F6', bgClass: 'bg-seq-4', label: '30–45%' },
  { binIndex: 4, color: '#94402F', textColor: '#FAF9F6', bgClass: 'bg-seq-5', label: '45–60%' },
  { binIndex: 5, color: '#6B2226', textColor: '#FAF9F6', bgClass: 'bg-seq-6', label: '≥60%' },
];

/** 严格按 04 §2.3 六档失败率顺序色阶返回配色与对比文字色。 */
export function failureRateBin(rate: number): FailureBinSpec {
  const pct = rate * 100;
  if (pct < 5) return FAILURE_BIN_LEGEND[0];
  if (pct < 15) return FAILURE_BIN_LEGEND[1];
  if (pct < 30) return FAILURE_BIN_LEGEND[2];
  if (pct < 45) return FAILURE_BIN_LEGEND[3];
  if (pct < 60) return FAILURE_BIN_LEGEND[4];
  return FAILURE_BIN_LEGEND[5];
}

export interface HeatmapBinPiece {
  gte?: number;
  lte?: number;
  min?: number;
  max?: number;
  color: string;
  textColor: string;
  label: string;
}

/** 04 §6.2 热力图运行时分位数动态 6 段分箱，保证 0 值独立渲染 #F5F3EE。 */
export function computeHeatmapBins(matrix: number[][]): HeatmapBinPiece[] {
  const positives = matrix
    .flat()
    .filter((v) => v > 0)
    .sort((a, b) => a - b);

  if (positives.length === 0) {
    return [];
  }

  const maxVal = positives[positives.length - 1];
  const quantiles = [0, 0.2, 0.45, 0.7, 0.88, 1.0].map((q) => {
    const idx = Math.min(positives.length - 1, Math.floor(q * (positives.length - 1)));
    return positives[idx];
  });

  // 整数边界去重构造连续闭区间
  const cuts: number[] = [];
  for (const val of quantiles) {
    if (cuts.length === 0 || val > cuts[cuts.length - 1]) {
      cuts.push(val);
    }
  }
  if (cuts[0] > 1) cuts[0] = 1;

  const numBins = Math.max(1, cuts.length - 1);
  const colors = FAILURE_BIN_LEGEND.slice(6 - Math.min(6, numBins));
  if (numBins === 1) {
    return [
      {
        gte: 1,
        lte: maxVal,
        min: 1,
        max: maxVal,
        color: colors[0].color,
        textColor: colors[0].textColor,
        label: maxVal === 1 ? '1' : `1–${maxVal}`,
      },
    ];
  }

  const pieces: HeatmapBinPiece[] = [];
  for (let i = 0; i < cuts.length - 1; i++) {
    const lo = i === 0 ? cuts[0] : cuts[i] + 1;
    const hi = i === cuts.length - 2 ? maxVal : cuts[i + 1];
    if (lo > hi) continue;
    const spec = colors[Math.min(colors.length - 1, i)];
    pieces.push({
      gte: lo,
      lte: hi,
      min: lo,
      max: hi,
      color: spec.color,
      textColor: spec.textColor,
      label: lo === hi ? `${lo}` : `${lo}–${hi}`,
    });
  }
  return pieces;
}

export type { ClusterNodeRead };
