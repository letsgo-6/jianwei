import { apiFetch } from './client';

export interface MappingConfig {
  mode: 'nested' | 'tabular';
  messages_field: string | null;
  conversation_id_field: string | null;
  role_field: string;
  content_field: string;
  timestamp_field: string | null;
  turn_field: string | null;
  role_aliases: Record<string, string>;
}

export interface ParseErrorSample {
  line: number;
  reason: 'invalid_json' | 'missing_content' | 'empty_conversation';
  snippet: string;
}

export interface PreviewMessage {
  role: string;
  content: string;
  turn: number;
  timestamp: string | null;
}

export interface PreviewConversation {
  source_id: string;
  started_at: string | null;
  turn_count: number;
  char_len: number;
  messages: PreviewMessage[];
}

export interface RedactionRuleConfig {
  id: string;
  name: string;
  regex: string;
  placeholder: string;
  enabled: boolean;
  order: number;
  builtin: boolean;
  warning?: string | null;
}

export interface RedactionRuleHit {
  rule_id: string;
  name: string;
  placeholder: string;
  enabled: boolean;
  hit_count: number;
  warning?: string | null;
}

export interface RedactionDiffMessage {
  source_id: string;
  role: string;
  turn: number;
  original: string;
  redacted: string;
  matched_rules: string[];
}

export interface RedactionPreviewResponse {
  dataset_id: string;
  scanned_conversations: number;
  total_hits: number;
  items: RedactionDiffMessage[];
  stats: RedactionRuleHit[];
}

export interface DatasetUploadResponse {
  dataset_id: string;
  name: string;
  source_format: 'json' | 'jsonl' | 'csv';
  file_size: number;
  detected_format: string;
  confidence: number;
  requires_manual: boolean;
  detected_schema: {
    available_fields?: string[];
    mapping?: MappingConfig;
  };
}

export interface MappingSuggestResponse {
  dataset_id: string;
  detected_format: string;
  confidence: number;
  requires_manual: boolean;
  available_fields: string[];
  mapping: MappingConfig;
  samples: Record<string, unknown>[];
}

export interface MappingConfirmResponse {
  dataset_id: string;
  mapping: MappingConfig;
  row_total: number;
  valid_conversations: number;
  row_skipped: number;
  skip_reasons: Record<string, number>;
  time_range: [string, string] | null;
  preview: PreviewConversation[];
  parse_errors: ParseErrorSample[];
}

export interface DatasetCommitRequest {
  sample_mode: 'full' | 'random';
  sample_size?: number | null;
  redaction_rules?: RedactionRuleConfig[] | null;
}

export interface DatasetCommitResponse {
  dataset_id: string;
  row_total: number;
  committed_conversations: number;
  committed_messages: number;
  row_skipped: number;
  skip_reasons: Record<string, number>;
  sample_mode: 'full' | 'random';
  sample_size: number | null;
  total_redactions: number;
  redaction_stats: RedactionRuleHit[];
}

export interface DatasetSummary {
  id: string;
  name: string;
  source_format: string;
  file_size: number;
  row_total: number;
  committed_conversations: number;
  row_skipped: number;
  skip_reasons: Record<string, number>;
  sample_mode: string;
  sample_size: number | null;
  created_at: string;
}

export interface DatasetListResponse {
  items: DatasetSummary[];
  total: number;
}

export async function listDatasets(): Promise<DatasetListResponse> {
  return apiFetch<DatasetListResponse>('/datasets');
}

export async function uploadDataset(file: File): Promise<DatasetUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);
  return apiFetch<DatasetUploadResponse>('/datasets', {
    method: 'POST',
    body: formData,
  });
}

export async function getMappingSuggestion(datasetId: string): Promise<MappingSuggestResponse> {
  return apiFetch<MappingSuggestResponse>(`/datasets/${encodeURIComponent(datasetId)}/mapping/suggest`);
}

export async function confirmMapping(
  datasetId: string,
  mapping: MappingConfig,
): Promise<MappingConfirmResponse> {
  return apiFetch<MappingConfirmResponse>(`/datasets/${encodeURIComponent(datasetId)}/mapping`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mapping }),
  });
}

export async function previewRedaction(
  datasetId: string,
  rules?: RedactionRuleConfig[] | null,
): Promise<RedactionPreviewResponse> {
  return apiFetch<RedactionPreviewResponse>(
    `/datasets/${encodeURIComponent(datasetId)}/redaction/preview`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rules: rules ?? null }),
    },
  );
}

export async function commitDataset(
  datasetId: string,
  payload: DatasetCommitRequest,
): Promise<DatasetCommitResponse> {
  return apiFetch<DatasetCommitResponse>(`/datasets/${encodeURIComponent(datasetId)}/commit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}
