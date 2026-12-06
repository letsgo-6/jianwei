import { apiFetch } from './client';
import type { RedactionRuleConfig } from './datasets';

export interface ModelPricing {
  in_per_1m: number;
  out_per_1m: number;
}

export interface ModelRoutingConfig {
  provider: 'mock' | 'openai_compatible';
  cheap: string;
  strong: string;
  judge: string;
  base_url: string;
  requests_per_minute: number;
}

export interface ClusteringConfig {
  embedding_provider: 'auto' | 'bge-m3' | 'local_fast';
  embedding_model: string;
  batch_size: number;
  random_state: number;
  umap_threshold: number;
  umap_n_components: number;
  min_cluster_size_ratio: number;
  min_cluster_size_floor: number;
  min_samples: number;
  tail_share_threshold: number;
  max_named_clusters: number;
}

export interface ScoringProfile {
  name: string;
  w1: number;
  w2: number;
  w3: number;
  w4: number;
}

export interface ScoringSettings {
  active_profile: string;
  profiles: ScoringProfile[];
  category_value_weights: Record<string, number>;
}

export interface AppSettingsPayload {
  redaction_rules: RedactionRuleConfig[];
  model_routing: ModelRoutingConfig;
  pricing: Record<string, ModelPricing>;
  default_budget_cap: number;
  clustering?: ClusteringConfig;
  scoring?: ScoringSettings;
}

export interface CustomRegexValidateRequest {
  name: string;
  regex: string;
  placeholder: string;
  dataset_id?: string | null;
}

export interface CustomRegexValidateResponse {
  valid: boolean;
  hit_count: number;
  sample_matches: string[];
  error: string | null;
}

export async function getSettings(): Promise<AppSettingsPayload> {
  return apiFetch<AppSettingsPayload>('/settings');
}

export async function updateSettings(payload: AppSettingsPayload): Promise<AppSettingsPayload> {
  return apiFetch<AppSettingsPayload>('/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function validateCustomRegex(
  payload: CustomRegexValidateRequest,
): Promise<CustomRegexValidateResponse> {
  return apiFetch<CustomRegexValidateResponse>('/settings/redaction/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
