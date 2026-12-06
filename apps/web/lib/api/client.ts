export interface ApiErrorPayload {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export class ApiClientError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: Record<string, unknown>;

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = payload.code;
    this.details = payload.details ?? {};
  }
}

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? '/api').replace(/\/$/, '');

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
  const response = await fetch(url, {
    ...init,
    cache: 'no-store',
  });

  if (!response.ok) {
    let payload: ApiErrorPayload = {
      code: `E_HTTP_${response.status}`,
      message: `请求失败（HTTP ${response.status}）`,
      details: {},
    };
    try {
      const data = (await response.json()) as { error?: ApiErrorPayload };
      if (data?.error?.message) {
        payload = data.error;
      }
    } catch {
      // 非 JSON 错误响应保留默认结构
    }
    throw new ApiClientError(response.status, payload);
  }

  return (await response.json()) as T;
}
