import { apiFetch } from './client';

export interface OpportunityComponents {
  share: number;
  failure_rate: number;
  value_weight: number;
  dsat_coeff: number;
}

export interface OpportunityEvidenceRef {
  conversation_id: string;
  source_id: string;
  task_summary: string;
  outcome: string;
  evidence: string;
}

export type OpportunityStatus = 'pending' | 'adopted' | 'ignored';

export interface OpportunityRead {
  id: string;
  job_id: string;
  cluster_id: string;
  cluster_label: string;
  parent_label: string | null;
  size: number;
  title: string;
  problem: string;
  suggestions: string[];
  evidence_conversations: OpportunityEvidenceRef[];
  components: OpportunityComponents;
  score: number;
  rank: number;
  status: OpportunityStatus;
  ignore_reason: string | null;
  card_md: string;
  cluster_adjusted?: boolean;
  cluster_adjust_note?: string | null;
  created_at: string;
  decided_at: string | null;
}

export interface OpportunityWeightsPayload {
  w1: number;
  w2: number;
  w3: number;
  w4: number;
}

export interface OpportunityListResponse {
  job_id: string;
  formula: string;
  weights: OpportunityWeightsPayload;
  active_profile: string;
  items: OpportunityRead[];
  total: number;
  adopted_count: number;
  ignored_count: number;
  pending_count: number;
  north_star_adoption_rate: number;
  unclassified_failed_count?: number;
  unclassified_cluster_count?: number;
  excluded_filtered_count?: number;
}

export interface OpportunityDecisionRequest {
  status: OpportunityStatus;
  ignore_reason?: string | null;
}

export interface OpportunityDecisionResponse {
  opportunity: OpportunityRead;
  adopted_count: number;
  ignored_count: number;
  pending_count: number;
  north_star_adoption_rate: number;
  unclassified_failed_count?: number;
  unclassified_cluster_count?: number;
  excluded_filtered_count?: number;
}

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? '/api').replace(/\/$/, '');

/**
 * 纯前端局部重算机会分，供权重滑块拖动时零网络请求即时排序使用。
 */
export function computeLocalOpportunityScore(
  components: OpportunityComponents,
  weights: OpportunityWeightsPayload,
): number {
  const shareTerm = Math.pow(Math.max(components.share, 0), weights.w1);
  const failureTerm = Math.pow(Math.max(components.failure_rate, 0), weights.w2);
  const valueTerm = Math.pow(Math.max(components.value_weight, 1e-6), weights.w3);
  const dsatTerm = Math.pow(Math.max(components.dsat_coeff, 1e-6), weights.w4);
  return Number((shareTerm * failureTerm * valueTerm * dsatTerm).toFixed(6));
}

export async function listJobOpportunities(
  jobId: string,
  params?: Partial<OpportunityWeightsPayload> & { status?: string | null },
): Promise<OpportunityListResponse> {
  const query = new URLSearchParams();
  if (params?.w1 !== undefined) query.set('w1', String(params.w1));
  if (params?.w2 !== undefined) query.set('w2', String(params.w2));
  if (params?.w3 !== undefined) query.set('w3', String(params.w3));
  if (params?.w4 !== undefined) query.set('w4', String(params.w4));
  if (params?.status) query.set('status', params.status);
  const qs = query.toString();
  return apiFetch<OpportunityListResponse>(
    `/jobs/${encodeURIComponent(jobId)}/opportunities${qs ? `?${qs}` : ''}`,
  );
}

export async function decideOpportunity(
  opportunityId: string,
  payload: OpportunityDecisionRequest,
): Promise<OpportunityDecisionResponse> {
  return apiFetch<OpportunityDecisionResponse>(
    `/opportunities/${encodeURIComponent(opportunityId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export function getOpportunityExportUrl(opportunityId: string): string {
  return `${API_BASE}/opportunities/${encodeURIComponent(opportunityId)}/export`;
}

export function getJobOpportunitiesExportUrl(
  jobId: string,
  weights?: Partial<OpportunityWeightsPayload>,
): string {
  const query = new URLSearchParams();
  if (weights?.w1 !== undefined) query.set('w1', String(weights.w1));
  if (weights?.w2 !== undefined) query.set('w2', String(weights.w2));
  if (weights?.w3 !== undefined) query.set('w3', String(weights.w3));
  if (weights?.w4 !== undefined) query.set('w4', String(weights.w4));
  const qs = query.toString();
  return `${API_BASE}/jobs/${encodeURIComponent(jobId)}/opportunities/export${qs ? `?${qs}` : ''}`;
}
