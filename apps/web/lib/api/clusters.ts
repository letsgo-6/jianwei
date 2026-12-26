import { apiFetch } from './client';

export interface ClusterNodeRead {
  id: string;
  level: number;
  parent_id: string | null;
  label: string;
  description: string;
  size: number;
  effective_size: number;
  share: number;
  success_rate: number;
  partial_rate: number;
  failure_rate: number;
  unknown_rate: number;
  dsat_rate: number;
  dsat_coeff: number;
  signal_breakdown: Record<string, number>;
  failure_breakdown: Record<string, number>;
  sample_conversation_ids: string[];
  value_weight: number;
  is_other: boolean;
  is_outlier: boolean;
  excluded: boolean;
  children: ClusterNodeRead[];
}

export interface OtherBucketRead {
  id: string;
  label: string;
  size: number;
  effective_size: number;
  share: number;
  failure_rate: number;
  dsat_rate: number;
  children: ClusterNodeRead[];
}

export interface ClusterOverrideRead {
  id: string;
  kind: 'rename' | 'merge' | 'move' | 'exclude';
  source_cluster_id: string | null;
  target_cluster_id: string | null;
  conversation_id: string | null;
  payload: Record<string, unknown>;
  note: string | null;
  created_at: string;
}

export interface ClusterOverrideCreateRequest {
  kind: 'rename' | 'merge' | 'move' | 'exclude';
  source_cluster_id?: string | null;
  target_cluster_id?: string | null;
  conversation_id?: string | null;
  payload?: Record<string, unknown>;
  note?: string | null;
}

export interface EffectiveClusterTreeResponse {
  job_id: string;
  total_conversations: number;
  total_effective_conversations: number;
  l2_count: number;
  l1_count: number;
  excluded_cluster_ids: string[];
  level2: ClusterNodeRead[];
  other_bucket: OtherBucketRead;
  overrides: ClusterOverrideRead[];
}

export interface ClusterSampleConversation {
  conversation_id: string;
  task_summary: string;
  outcome: string;
  failure_types: string[];
  signals: string[];
  evidence: string;
  membership_prob: number;
}

export interface ClusterDetailResponse {
  job_id: string;
  cluster: ClusterNodeRead;
  parent_label: string | null;
  samples: ClusterSampleConversation[];
  children_clusters: ClusterNodeRead[];
}

export interface ClusterStabilityResponse {
  job_id: string;
  compare_job_id: string;
  ari: number;
  shared_conversations: number;
}

export async function getEffectiveClusters(
  jobId: string,
  includeExcluded = false,
): Promise<EffectiveClusterTreeResponse> {
  const qs = includeExcluded ? '?include_excluded=true' : '';
  return apiFetch<EffectiveClusterTreeResponse>(
    `/jobs/${encodeURIComponent(jobId)}/clusters${qs}`,
  );
}

export async function applyClusterOverride(
  jobId: string,
  payload: ClusterOverrideCreateRequest,
): Promise<EffectiveClusterTreeResponse> {
  return apiFetch<EffectiveClusterTreeResponse>(
    `/jobs/${encodeURIComponent(jobId)}/clusters/overrides`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export async function deleteClusterOverride(
  jobId: string,
  overrideId: string,
): Promise<EffectiveClusterTreeResponse> {
  return apiFetch<EffectiveClusterTreeResponse>(
    `/jobs/${encodeURIComponent(jobId)}/clusters/overrides/${encodeURIComponent(overrideId)}`,
    {
      method: 'DELETE',
    },
  );
}

export async function getClusterDetail(
  jobId: string,
  clusterId: string,
): Promise<ClusterDetailResponse> {
  return apiFetch<ClusterDetailResponse>(
    `/jobs/${encodeURIComponent(jobId)}/clusters/${encodeURIComponent(clusterId)}`,
  );
}

export async function getClusterStability(
  jobId: string,
  compareJobId?: string,
): Promise<ClusterStabilityResponse> {
  const qs = compareJobId ? `?compare_job_id=${encodeURIComponent(compareJobId)}` : '';
  return apiFetch<ClusterStabilityResponse>(
    `/jobs/${encodeURIComponent(jobId)}/clusters/stability${qs}`,
  );
}
