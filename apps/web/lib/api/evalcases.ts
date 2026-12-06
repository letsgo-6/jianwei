import { apiFetch } from './client';

export type EvalCaseStatus = 'draft' | 'confirmed' | 'rejected';

export interface EvalRubricPayload {
  must: string[];
  must_not: string[];
}

export interface EvalCaseContextItem {
  role: 'user';
  content: string;
  turn: number;
}

export interface EvalCaseDuplicateRef {
  id: string;
  source_conversation_id: string;
  source_id: string;
  input: string;
}

export interface EvalCaseRead {
  id: string;
  job_id: string;
  source_conversation_id: string;
  source_id: string;
  cluster_id: string | null;
  cluster_label: string;
  failure_type: string;
  input: string;
  context: EvalCaseContextItem[];
  rubric: EvalRubricPayload;
  status: EvalCaseStatus;
  edited: boolean;
  reject_reason: string | null;
  review_ms: number | null;
  dedup_group: string | null;
  duplicate_count: number;
  duplicates: EvalCaseDuplicateRef[];
  created_at: string;
}

export interface EvalCaseStats {
  total_primary: number;
  draft_count: number;
  confirmed_count: number;
  rejected_count: number;
  dedup_folded_count: number;
  reviewed_count: number;
  approval_rate: number;
  avg_review_ms: number | null;
}

export interface EvalCaseListResponse {
  job_id: string;
  items: EvalCaseRead[];
  stats: EvalCaseStats;
}

export interface EvalCaseGenerateRequest {
  cluster_ids?: string[] | null;
  opportunity_id?: string | null;
  max_cases?: number;
}

export interface EvalCaseGenerateResponse {
  job_id: string;
  job_stage_id: string;
  created_count: number;
  skipped_existing_count: number;
  dedup_folded_count: number;
  total_primary: number;
}

export interface EvalCasePatchRequest {
  status?: EvalCaseStatus;
  rubric?: EvalRubricPayload;
  reject_reason?: string | null;
  review_ms?: number | null;
  edited?: boolean;
}

export interface EvalCasePatchResponse {
  case: EvalCaseRead;
  stats: EvalCaseStats;
}

export interface EvalSetSummary {
  job_id: string;
  job_name: string;
  dataset_name: string;
  status: string;
  total_primary: number;
  confirmed_count: number;
  draft_count: number;
  rejected_count: number;
  dedup_folded_count: number;
  approval_rate: number;
  avg_review_ms: number | null;
  created_at: string;
}

export interface EvalSetListResponse {
  items: EvalSetSummary[];
}

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? '/api').replace(/\/$/, '');

export async function listEvalSets(): Promise<EvalSetListResponse> {
  return apiFetch<EvalSetListResponse>('/evalsets');
}

export async function listJobEvalCases(
  jobId: string,
  params?: { status?: string | null; clusterId?: string | null },
): Promise<EvalCaseListResponse> {
  const query = new URLSearchParams();
  if (params?.status) query.set('status', params.status);
  if (params?.clusterId) query.set('cluster_id', params.clusterId);
  const qs = query.toString();
  return apiFetch<EvalCaseListResponse>(
    `/jobs/${encodeURIComponent(jobId)}/evalcases${qs ? `?${qs}` : ''}`,
  );
}

export async function generateJobEvalCases(
  jobId: string,
  payload: EvalCaseGenerateRequest = {},
): Promise<EvalCaseGenerateResponse> {
  return apiFetch<EvalCaseGenerateResponse>(
    `/jobs/${encodeURIComponent(jobId)}/evalcases/generate`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
}

export async function patchEvalCase(
  caseId: string,
  payload: EvalCasePatchRequest,
): Promise<EvalCasePatchResponse> {
  return apiFetch<EvalCasePatchResponse>(`/evalcases/${encodeURIComponent(caseId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export function getEvalCasesExportUrl(
  jobId: string,
  format: 'jsonl' | 'promptfoo' = 'jsonl',
  status: 'confirmed' | 'all' = 'confirmed',
): string {
  const query = new URLSearchParams({ format, status });
  return `${API_BASE}/jobs/${encodeURIComponent(jobId)}/evalcases/export?${query.toString()}`;
}
