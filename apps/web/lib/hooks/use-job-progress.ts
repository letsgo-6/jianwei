'use client';

import {
  createContext,
  createElement,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import { getJobDetail, jobEventsUrl, type JobDetailResponse, type JobLogEntry } from '../api/jobs';

export type ProgressConnectionMode = 'sse' | 'polling' | 'closed';

const ACTIVE_STATUSES = new Set(['pending', 'running']);
const MAX_SSE_RETRIES = 3;
const POLL_INTERVAL_MS = 10_000;

interface StageEventPayload {
  stage: string;
  status: string;
  done: number;
  total: number;
  failed: number;
  eta_sec: number | null;
}

interface CostEventPayload {
  spent: number;
  cap: number;
  currency?: string;
}

interface DoneEventPayload {
  status: string;
  duration_sec?: number;
}

export function useJobProgress(jobId: string) {
  const [job, setJob] = useState<JobDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [connectionMode, setConnectionMode] = useState<ProgressConnectionMode>('closed');

  const esRef = useRef<EventSource | null>(null);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const retryCountRef = useRef(0);
  const mountedRef = useRef(true);

  const clearTimers = useCallback(() => {
    if (retryTimerRef.current) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
  }, []);

  const refresh = useCallback(async (): Promise<JobDetailResponse | null> => {
    try {
      const detail = await getJobDetail(jobId);
      if (!mountedRef.current) return null;
      setJob(detail);
      setError(null);
      setLoading(false);
      return detail;
    } catch (err) {
      if (!mountedRef.current) return null;
      setError(err instanceof Error ? err.message : '加载任务详情失败');
      setLoading(false);
      return null;
    }
  }, [jobId]);

  const startPolling = useCallback(() => {
    if (pollTimerRef.current) return;
    setConnectionMode('polling');
    pollTimerRef.current = setInterval(async () => {
      const latest = await refresh();
      if (latest && !ACTIVE_STATUSES.has(latest.status)) {
        if (pollTimerRef.current) {
          clearInterval(pollTimerRef.current);
          pollTimerRef.current = null;
        }
        setConnectionMode('closed');
      }
    }, POLL_INTERVAL_MS);
  }, [refresh]);

  const connectSse = useCallback(() => {
    if (!mountedRef.current || typeof EventSource === 'undefined') {
      startPolling();
      return;
    }
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }

    const es = new EventSource(jobEventsUrl(jobId));
    esRef.current = es;
    setConnectionMode('sse');

    es.onopen = () => {
      retryCountRef.current = 0;
    };

    es.addEventListener('stage', (ev: MessageEvent<string>) => {
      try {
        const data = JSON.parse(ev.data) as StageEventPayload;
        setJob((prev) => {
          if (!prev) return prev;
          const nextStages = prev.stages.map((s) =>
            s.stage_key === data.stage
              ? {
                  ...s,
                  status: data.status,
                  done: data.done,
                  total: data.total,
                  failed: data.failed,
                }
              : s,
          );
          return {
            ...prev,
            status: ACTIVE_STATUSES.has(prev.status) ? 'running' : prev.status,
            stage_current: data.stage,
            eta_sec: data.eta_sec ?? prev.eta_sec,
            stages: nextStages,
          };
        });
      } catch {
        // 忽略单条解析异常
      }
    });

    es.addEventListener('cost', (ev: MessageEvent<string>) => {
      try {
        const data = JSON.parse(ev.data) as CostEventPayload;
        setJob((prev) =>
          prev
            ? {
                ...prev,
                cost_spent: data.spent,
                budget_cap: data.cap,
              }
            : prev,
        );
      } catch {
        // 忽略单条解析异常
      }
    });

    es.addEventListener('log', (ev: MessageEvent<string>) => {
      try {
        const entry = JSON.parse(ev.data) as JobLogEntry;
        setJob((prev) => {
          if (!prev) return prev;
          const duplicate = prev.recent_logs.some(
            (item) => item.ts === entry.ts && item.message === entry.message,
          );
          if (duplicate) return prev;
          return {
            ...prev,
            recent_logs: [...prev.recent_logs, entry].slice(-80),
          };
        });
      } catch {
        // 忽略单条解析异常
      }
    });

    es.addEventListener('done', (ev: MessageEvent<string>) => {
      try {
        const data = JSON.parse(ev.data) as DoneEventPayload;
        setJob((prev) => (prev ? { ...prev, status: data.status, eta_sec: 0 } : prev));
      } catch {
        // 忽略单条解析异常
      }
      clearTimers();
      setConnectionMode('closed');
      void refresh();
    });

    es.onerror = () => {
      es.close();
      if (esRef.current === es) {
        esRef.current = null;
      }
      if (!mountedRef.current) return;

      retryCountRef.current += 1;
      if (retryCountRef.current <= MAX_SSE_RETRIES) {
        const delayMs = retryCountRef.current * 1500;
        retryTimerRef.current = setTimeout(() => {
          if (mountedRef.current) {
            connectSse();
          }
        }, delayMs);
      } else {
        startPolling();
      }
    };
  }, [clearTimers, jobId, refresh, startPolling]);

  useEffect(() => {
    mountedRef.current = true;
    clearTimers();
    retryCountRef.current = 0;

    if (!jobId) {
      setLoading(false);
      return () => {
        mountedRef.current = false;
        clearTimers();
      };
    }

    void (async () => {
      const detail = await refresh();
      if (!mountedRef.current) return;
      if (detail && ACTIVE_STATUSES.has(detail.status)) {
        connectSse();
      } else {
        setConnectionMode('closed');
      }
    })();

    return () => {
      mountedRef.current = false;
      clearTimers();
    };
  }, [clearTimers, connectSse, refresh]);

  const reconnect = useCallback(async () => {
    clearTimers();
    retryCountRef.current = 0;
    const detail = await refresh();
    if (detail && ACTIVE_STATUSES.has(detail.status)) {
      connectSse();
    }
  }, [clearTimers, connectSse, refresh]);

  return {
    job,
    loading,
    error,
    connectionMode,
    refresh: reconnect,
  };
}

type JobProgressValue = ReturnType<typeof useJobProgress>;

const JobProgressContext = createContext<JobProgressValue | null>(null);

export function JobProgressProvider({
  jobId,
  children,
}: {
  jobId: string;
  children: ReactNode;
}) {
  const value = useJobProgress(jobId);
  return createElement(JobProgressContext.Provider, { value }, children);
}

export function useJobProgressContext(jobId: string): JobProgressValue {
  const ctx = useContext(JobProgressContext);
  const fallback = useJobProgress(ctx ? '' : jobId);
  return ctx ?? fallback;
}

