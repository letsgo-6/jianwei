import { apiFetch } from './client';

export interface EstimateBreakdownItem {
  stage: string;
  label: string;
  model: string;
  estimated_cost: number;
}

export interface JobEstimateRequest {
  dataset_id: string;
  sample_mode?: 'full' | 'random';
  sample_size?: number | null;
  prompt_version?: string;
  budget_cap?: number;
  provider?: 'mock' | 'openai_compatible' | null;
  max_stage?: 'redact' | 'label' | 'embed' | 'cluster' | 'name' | 'score' | 'evalgen';
  template?: string;
}

export interface JobEstimateResponse {
  dataset_id: string;
  conversation_count: number;
  avg_input_tokens: number;
  avg_output_tokens: number;
  cost: number;
  duration_sec: number;
  currency: string;
  model: string;
  prompt_version: string;
  breakdown: EstimateBreakdownItem[];
}

export interface JobCreateRequest {
  dataset_id: string;
  name?: string | null;
  prompt_version?: string;
  budget_cap?: number;
  concurrency?: number;
  template?: string;
  provider?: 'mock' | 'openai_compatible' | null;
  max_stage?: 'redact' | 'label' | 'embed' | 'cluster' | 'name' | 'score' | 'evalgen';
}

export interface JobCreateResponse {
  job_id: string;
  status: string;
}

export interface JobStageRead {
  stage_key: string;
  label: string;
  status: string;
  total: number;
  done: number;
  failed: number;
  cost_spent: number;
  attempts: number;
  last_error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobLogEntry {
  ts: string;
  level: string;
  message: string;
}

export interface JobSummary {
  id: string;
  dataset_id: string;
  dataset_name: string;
  name: string;
  status: string;
  stage_current: string | null;
  is_demo: boolean;
  cost_estimated: number;
  cost_spent: number;
  budget_cap: number;
  total_conversations: number;
  done_conversations: number;
  failed_conversations: number;
  failure_rate?: number | null;
  dsat_rate?: number | null;
  duration_sec?: number | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobListResponse {
  items: JobSummary[];
  total: number;
}

export interface JobDetailResponse {
  id: string;
  dataset_id: string;
  dataset_name: string;
  name: string;
  status: string;
  stage_current: string | null;
  is_demo: boolean;
  cost_estimated: number;
  cost_spent: number;
  budget_cap: number;
  eta_sec: number | null;
  config: Record<string, unknown>;
  error: Record<string, unknown> | null;
  stages: JobStageRead[];
  recent_logs: JobLogEntry[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? '/api').replace(/\/$/, '');

export function jobEventsUrl(jobId: string): string {
  return `${API_BASE}/jobs/${encodeURIComponent(jobId)}/events`;
}

export async function estimateJob(payload: JobEstimateRequest): Promise<JobEstimateResponse> {
  return apiFetch<JobEstimateResponse>('/jobs/estimate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function createJob(payload: JobCreateRequest): Promise<JobCreateResponse> {
  return apiFetch<JobCreateResponse>('/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function listJobs(): Promise<JobListResponse> {
  return apiFetch<JobListResponse>('/jobs');
}

export async function getJobDetail(jobId: string): Promise<JobDetailResponse> {
  return apiFetch<JobDetailResponse>(`/jobs/${encodeURIComponent(jobId)}`);
}

export async function resumeJob(
  jobId: string,
  budgetCap?: number | null,
): Promise<JobCreateResponse> {
  return apiFetch<JobCreateResponse>(`/jobs/${encodeURIComponent(jobId)}/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(budgetCap != null ? { budget_cap: budgetCap } : {}),
  });
}

export async function cancelJob(jobId: string): Promise<JobCreateResponse> {
  return apiFetch<JobCreateResponse>(`/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: 'POST',
  });
}

export function formatDurationZh(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) {
    return '计算中';
  }
  if (seconds < 60) {
    return '不足 1 分钟';
  }
  const totalMinutes = Math.round(seconds / 60);
  if (totalMinutes < 60) {
    return `约 ${totalMinutes} 分钟`;
  }
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  if (mins === 0) {
    return `约 ${hours} 小时`;
  }
  return `约 ${hours} 小时 ${mins} 分钟`;
}
