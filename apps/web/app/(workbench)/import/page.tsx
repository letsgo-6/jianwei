'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Loader2, Trash2, Upload } from 'lucide-react';
import {
  ANALYSIS_TEMPLATES,
  type AnalysisMaxStage,
  type AnalysisTemplateKey,
} from '@/components/domain/start-analysis-drawer';
import { ConversationPreview } from '@/components/domain/conversation-preview';
import { DesensitizeDiff } from '@/components/domain/desensitize-diff';
import { MapFieldRow } from '@/components/domain/map-field-row';
import { VerticalStepper } from '@/components/domain/vertical-stepper';
import { StatusBadge } from '@/components/primitives/status-badge';
import {
  commitDataset,
  confirmMapping,
  getMappingSuggestion,
  previewRedaction,
  uploadDataset,
  type MappingConfig,
  type RedactionRuleConfig,
} from '@/lib/api/datasets';
import {
  createJob,
  estimateJob,
  formatDurationZh,
  type JobEstimateResponse,
} from '@/lib/api/jobs';
import { getSettings, validateCustomRegex } from '@/lib/api/settings';
import { formatBytes, formatDateTime, formatNumber } from '@/lib/format';
import { useImportStore, type ImportStep } from '@/lib/stores/import-store';

const REASON_LABELS: Record<string, string> = {
  invalid_json: 'JSON 语法错误',
  missing_content: '内容字段缺失或为空',
  empty_conversation: '空会话（无消息轮次）',
};

const FORMAT_LABELS: Record<string, string> = {
  wildchat: 'WildChat 格式',
  openai_messages: 'OpenAI Messages 格式',
  nested_generic: '嵌套消息数组',
  tabular: '通用扁平表头',
  unknown: '未自动识别（需手动映射）',
};

export default function ImportPage() {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const {
    step,
    dataset,
    suggest,
    mapping,
    preview,
    redactionRules,
    redactionPreview,
    sampleMode,
    sampleSize,
    commitResult,
    setStep,
    setUploaded,
    setMapping,
    setPreview,
    setRedactionRules,
    setRedactionPreview,
    setSampleMode,
    setSampleSize,
    setCommitResult,
    reset,
  } = useImportStore();

  const [dragOver, setDragOver] = useState(false);
  const [uploadStage, setUploadStage] = useState<0 | 1 | 2 | 3>(0);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [maxReachedStep, setMaxReachedStep] = useState<ImportStep>(1);

  // 自定义正则本地输入态
  const [customName, setCustomName] = useState('');
  const [customRegex, setCustomRegex] = useState('');
  const [customPlaceholder, setCustomPlaceholder] = useState('');
  const [customTestInfo, setCustomTestInfo] = useState<{
    valid: boolean;
    hitCount: number;
    samples: string[];
    error: string | null;
  } | null>(null);

  // Step 4 成本预估与分析任务参数
  const [templateKey, setTemplateKey] = useState<AnalysisTemplateKey>('full_report');
  const [maxStage, setMaxStage] = useState<AnalysisMaxStage>('evalgen');
  const [promptVersion, setPromptVersion] = useState<string>('v0.5');
  const [budgetCap, setBudgetCap] = useState<number>(60);
  const [estimate, setEstimate] = useState<JobEstimateResponse | null>(null);
  const [estimating, setEstimating] = useState(false);

  useEffect(() => {
    if (step > maxReachedStep) {
      setMaxReachedStep(step);
    }
  }, [step, maxReachedStep]);

  const effectiveSampleCount =
    sampleMode === 'random'
      ? Math.min(sampleSize, preview?.valid_conversations ?? sampleSize)
      : (preview?.valid_conversations ?? 0);

  const effectiveDatasetId = dataset?.dataset_id ?? null;
  useEffect(() => {
    if (step !== 4 || !effectiveDatasetId || commitResult) {
      return;
    }
    const targetCount =
      sampleMode === 'random'
        ? Math.min(sampleSize, preview?.valid_conversations ?? sampleSize)
        : (preview?.valid_conversations ?? 0);
    if (targetCount <= 0) {
      return;
    }
    let cancelled = false;
    setEstimating(true);
    const timer = setTimeout(async () => {
      try {
      if (!cancelled) {
        const res = await estimateJob({
          dataset_id: effectiveDatasetId,
          sample_mode: 'random',
          sample_size: targetCount,
          prompt_version: promptVersion,
          budget_cap: budgetCap,
          max_stage: maxStage,
          template: templateKey,
        });
        if (!cancelled) {
          setEstimate(res);
        }
      }
      } catch {
        if (!cancelled) {
          setEstimate(null);
        }
      } finally {
        if (!cancelled) {
          setEstimating(false);
        }
      }
    }, 180);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [step, effectiveDatasetId, commitResult, sampleMode, sampleSize, preview?.valid_conversations, promptVersion, budgetCap, maxStage, templateKey]);

  const handleFile = useCallback(
    async (file: File) => {
      setErrorMsg(null);
      setBusy(true);
      setUploadStage(1);
      try {
        const uploaded = await uploadDataset(file);
        setUploadStage(2);
        const suggested = await getMappingSuggestion(uploaded.dataset_id);
        setUploadStage(3);
        setUploaded(uploaded, suggested);
        setMaxReachedStep(2);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '文件上传或探测失败，请检查文件格式。');
      } finally {
        setBusy(false);
        setUploadStage(0);
      }
    },
    [setUploaded],
  );

  const runPreview = useCallback(
    async (dsId: string, nextMapping: MappingConfig) => {
      setErrorMsg(null);
      setBusy(true);
      try {
        const res = await confirmMapping(dsId, nextMapping);
        setPreview(res);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '字段映射校验失败');
      } finally {
        setBusy(false);
      }
    },
    [setPreview],
  );

  const handleNextFromStep1 = async () => {
    if (!dataset || !mapping) return;
    setStep(2);
    if (suggest && !suggest.requires_manual && !preview) {
      await runPreview(dataset.dataset_id, mapping);
    }
  };

  const handleReSuggest = async () => {
    if (!dataset) return;
    setErrorMsg(null);
    setBusy(true);
    try {
      const suggested = await getMappingSuggestion(dataset.dataset_id);
      setUploaded(dataset, suggested);
      if (!suggested.requires_manual) {
        const res = await confirmMapping(dataset.dataset_id, suggested.mapping);
        setPreview(res);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '重新识别失败');
    } finally {
      setBusy(false);
    }
  };

  const runRedactionPreview = useCallback(
    async (dsId: string, rulesOverride?: RedactionRuleConfig[] | null) => {
      setErrorMsg(null);
      setBusy(true);
      try {
        let rules = rulesOverride ?? redactionRules;
        if (!rules) {
          const settings = await getSettings();
          rules = settings.redaction_rules;
          setRedactionRules(rules);
        }
        const res = await previewRedaction(dsId, rules);
        setRedactionPreview(res);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '脱敏预览失败');
      } finally {
        setBusy(false);
      }
    },
    [redactionRules, setRedactionPreview, setRedactionRules],
  );

  const handleNextFromStep2 = async () => {
    if (!dataset || !mapping) return;
    if (!preview) {
      setErrorMsg(null);
      setBusy(true);
      try {
        const res = await confirmMapping(dataset.dataset_id, mapping);
        setPreview(res);
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '字段映射校验失败');
        setBusy(false);
        return;
      } finally {
        setBusy(false);
      }
    }
    setStep(3);
    await runRedactionPreview(dataset.dataset_id);
  };

  const handleToggleRule = async (ruleId: string) => {
    if (!dataset || !redactionRules) return;
    const nextRules = redactionRules.map((r) =>
      r.id === ruleId ? { ...r, enabled: !r.enabled } : r,
    );
    setRedactionRules(nextRules);
    await runRedactionPreview(dataset.dataset_id, nextRules);
  };

  const handleTestCustomRegex = async () => {
    if (!dataset) return;
    setCustomTestInfo(null);
    try {
      const res = await validateCustomRegex({
        name: customName.trim() || '自定义规则',
        regex: customRegex,
        placeholder: customPlaceholder.trim() || '[自定义]',
        dataset_id: dataset.dataset_id,
      });
      setCustomTestInfo({
        valid: res.valid,
        hitCount: res.hit_count,
        samples: res.sample_matches,
        error: res.error,
      });
    } catch (err) {
      setCustomTestInfo({
        valid: false,
        hitCount: 0,
        samples: [],
        error: err instanceof Error ? err.message : '校验请求失败',
      });
    }
  };

  const handleAddCustomRule = async () => {
    if (!dataset || !redactionRules) return;
    if (!customName.trim() || !customRegex.trim() || !customPlaceholder.trim()) {
      setErrorMsg('请填写自定义规则的名称、正则表达式与占位符。');
      return;
    }
    const check = await validateCustomRegex({
      name: customName.trim(),
      regex: customRegex,
      placeholder: customPlaceholder.trim(),
      dataset_id: dataset.dataset_id,
    });
    if (!check.valid) {
      setCustomTestInfo({
        valid: false,
        hitCount: 0,
        samples: [],
        error: check.error,
      });
      return;
    }
    const nextRule: RedactionRuleConfig = {
      id: `custom_${Date.now()}`,
      name: customName.trim(),
      regex: customRegex,
      placeholder: customPlaceholder.trim(),
      enabled: true,
      order: 100 + redactionRules.length,
      builtin: false,
    };
    const nextRules = [...redactionRules, nextRule];
    setRedactionRules(nextRules);
    setCustomName('');
    setCustomRegex('');
    setCustomPlaceholder('');
    setCustomTestInfo(null);
    await runRedactionPreview(dataset.dataset_id, nextRules);
  };

  const handleRemoveCustomRule = async (ruleId: string) => {
    if (!dataset || !redactionRules) return;
    const nextRules = redactionRules.filter((r) => r.id !== ruleId);
    setRedactionRules(nextRules);
    await runRedactionPreview(dataset.dataset_id, nextRules);
  };

  const handleCommit = async () => {
    if (!dataset) return;
    setErrorMsg(null);
    setBusy(true);
    try {
      const res = await commitDataset(dataset.dataset_id, {
        sample_mode: sampleMode,
        sample_size: sampleMode === 'random' ? sampleSize : null,
        redaction_rules: redactionRules,
      });
      setCommitResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '导入提交失败');
    } finally {
      setBusy(false);
    }
  };

  const handleStartAnalysis = async () => {
    if (!dataset) return;
    setErrorMsg(null);
    setBusy(true);
    try {
      if (!commitResult) {
        const committed = await commitDataset(dataset.dataset_id, {
          sample_mode: sampleMode,
          sample_size: sampleMode === 'random' ? sampleSize : null,
          redaction_rules: redactionRules,
        });
        setCommitResult(committed);
      }
      const created = await createJob({
        dataset_id: dataset.dataset_id,
        name: `${dataset.name} · 意图分析`,
        prompt_version: promptVersion,
        budget_cap: budgetCap,
        template: templateKey,
        max_stage: maxStage,
      });
      reset();
      router.push(`/jobs/${created.job_id}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '发起分析任务失败');
    } finally {
      setBusy(false);
    }
  };

  const updateMappingField = (patch: Partial<MappingConfig>) => {
    if (!mapping) return;
    setMapping({ ...mapping, ...patch });
    // 修改映射后清空旧预览，促使重新校验
    useImportStore.setState({ preview: null });
  };

  const availableFields = suggest?.available_fields ?? [];
  const canProceedStep2 =
    Boolean(mapping) &&
    Boolean(mapping?.role_field) &&
    Boolean(mapping?.content_field) &&
    (mapping?.mode !== 'nested' || Boolean(mapping?.messages_field));

  return (
    <div className="flex min-h-screen flex-col">
      <div className="mx-auto w-full max-w-content-max flex-1 px-6 pt-8 pb-12 xl:px-10">
        {/* 页头 72px */}
        <header className="flex min-h-[72px] items-center justify-between border-b border-line pb-4">
          <div>
            <h1 className="font-display text-xl font-semi text-ink">导入日志</h1>
            <p className="mt-1 text-sm text-ink-muted">4 步，约 3 分钟，不会消耗模型预算</p>
          </div>
          {dataset ? (
            <button
              type="button"
              onClick={() => {
                reset();
                setMaxReachedStep(1);
                setErrorMsg(null);
              }}
              className="text-sm text-ink-muted transition-colors duration-fast hover:text-ink"
            >
              重新选择文件
            </button>
          ) : null}
        </header>

        {/* 双栏：左侧 240 步进器 + 右侧 max 880 步内容 */}
        <div className="mt-8 grid grid-cols-[200px_minmax(0,1fr)] gap-8 xl:grid-cols-[240px_minmax(0,880px)] xl:gap-10">
          <VerticalStepper
            currentStep={step}
            maxReachedStep={maxReachedStep}
            onSelectStep={(target) => {
              if (!busy && !commitResult) {
                setStep(target);
              }
            }}
          />

          <div className="min-h-[440px] min-w-0">
            {errorMsg ? (
              <div
                role="alert"
                className="mb-6 rounded-sm border border-danger bg-danger-wash px-4 py-3 text-sm text-danger"
              >
                {errorMsg}
              </div>
            ) : null}

            {/* ── 第 1 步：上传 ── */}
            {step === 1 ? (
              <section>
                <h2 className="font-display text-lg font-medium text-ink">上传对话日志</h2>
                <p className="mt-1 text-sm text-ink-muted">
                  支持 JSON / JSONL / CSV，单次最大 200MB
                </p>

                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".json,.jsonl,.csv"
                  className="sr-only"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void handleFile(f);
                    e.target.value = '';
                  }}
                />

                {busy && uploadStage > 0 ? (
                  <div className="mt-6 rounded-md border border-line bg-surface p-6">
                    <ul className="space-y-2">
                      {[
                        { idx: 1, label: '读取文件' },
                        { idx: 2, label: '识别字段' },
                        { idx: 3, label: '校验结构' },
                      ].map((row) => {
                        const done = uploadStage > row.idx;
                        const active = uploadStage === row.idx;
                        return (
                          <li key={row.idx} className="flex h-8 items-center gap-3 text-sm">
                            {done ? (
                              <Check className="h-4 w-4 text-success" />
                            ) : active ? (
                              <Loader2 className="h-4 w-4 animate-spin text-accent" />
                            ) : (
                              <span className="h-4 w-4 rounded-full border border-line-strong" />
                            )}
                            <span className={active ? 'font-medium text-ink' : 'text-ink-muted'}>
                              {row.label}
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                ) : (
                  <div
                    onDragOver={(e) => {
                      e.preventDefault();
                      setDragOver(true);
                    }}
                    onDragLeave={() => setDragOver(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragOver(false);
                      const f = e.dataTransfer.files?.[0];
                      if (f) void handleFile(f);
                    }}
                    className={`mt-6 flex h-[200px] flex-col items-center justify-center rounded-md border transition-colors duration-fast ${
                      dragOver
                        ? 'border-accent bg-surface-selected'
                        : 'border-line-strong bg-surface'
                    }`}
                  >
                    <Upload className="h-5 w-5 text-ink-muted" strokeWidth={1.75} />
                    <p className="mt-3 text-base text-ink">拖入文件，或点击选择</p>
                    <p className="mt-1 text-xs text-ink-muted">JSON / JSONL / CSV · 最大 200MB</p>
                    <button
                      type="button"
                      onClick={() => fileInputRef.current?.click()}
                      className="mt-4 inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                    >
                      选择文件
                    </button>
                  </div>
                )}

                {dataset && suggest ? (
                  <div className="mt-6 rounded-md border border-line bg-surface p-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-base font-medium text-ink tabular-nums">
                        已读取：{dataset.name} · {formatBytes(dataset.file_size)}
                      </p>
                      <StatusBadge variant={suggest.requires_manual ? 'warn' : 'success'}>
                        {FORMAT_LABELS[suggest.detected_format] ?? suggest.detected_format} ·{' '}
                        {Math.round(suggest.confidence * 100)}%
                      </StatusBadge>
                    </div>
                    <p className="mt-2 text-sm text-ink-muted">
                      {suggest.requires_manual
                        ? '识别置信度低于 60%，下一步需要你手动确认字段映射。'
                        : '字段结构已自动识别，可直接进入下一步查看 5 条渲染预览。'}
                    </p>
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* ── 第 2 步：字段映射与预览 ── */}
            {step === 2 && dataset && mapping ? (
              <section className="space-y-6">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <h2 className="font-display text-lg font-medium text-ink">字段映射</h2>
                    <p className="mt-1 text-sm text-ink-muted">
                      识别模式：
                      {mapping.mode === 'nested' ? '嵌套消息数组（如 WildChat / OpenAI）' : '扁平多行表头（按会话 ID 聚合）'}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label="结构模式"
                      value={mapping.mode}
                      onChange={(e) =>
                        updateMappingField({
                          mode: e.target.value as 'nested' | 'tabular',
                        })
                      }
                      className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                    >
                      <option value="nested">嵌套消息数组</option>
                      <option value="tabular">扁平多行表头</option>
                    </select>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleReSuggest()}
                      className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-sm text-ink transition-colors duration-fast hover:bg-surface-hover"
                    >
                      重新自动识别
                    </button>
                  </div>
                </div>

                {suggest?.requires_manual ? (
                  <div className="rounded-sm border border-warn bg-warn-wash px-4 py-3 text-sm text-warn-text">
                    自动识别置信度不足 60%，请手动指定下方的目标字段并点击「生成预览与校验」。
                  </div>
                ) : null}

                <div className="overflow-hidden rounded-sm border border-line bg-surface">
                  {mapping.mode === 'nested' ? (
                    <MapFieldRow
                      id="messages-field"
                      targetLabel="消息数组字段"
                      required
                      value={mapping.messages_field ?? ''}
                      options={availableFields}
                      autoDetected={Boolean(suggest && !suggest.requires_manual)}
                      onChange={(v) => updateMappingField({ messages_field: v || null })}
                    />
                  ) : null}

                  <MapFieldRow
                    id="conv-id-field"
                    targetLabel="会话 ID 字段"
                    value={mapping.conversation_id_field ?? ''}
                    options={availableFields}
                    autoDetected={Boolean(mapping.conversation_id_field)}
                    onChange={(v) => updateMappingField({ conversation_id_field: v || null })}
                  />

                  {mapping.mode === 'nested' ? (
                    <>
                      <div className="flex h-[52px] items-center justify-between border-b border-line bg-surface px-4">
                        <label htmlFor="nested-role-input" className="text-sm text-ink">
                          嵌套消息 · 角色键名 <span className="text-2xs text-ink-muted">必选</span>
                        </label>
                        <input
                          id="nested-role-input"
                          type="text"
                          value={mapping.role_field}
                          onChange={(e) => updateMappingField({ role_field: e.target.value })}
                          className="h-8 w-[220px] rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                        />
                      </div>
                      <div className="flex h-[52px] items-center justify-between border-b border-line bg-surface px-4">
                        <label htmlFor="nested-content-input" className="text-sm text-ink">
                          嵌套消息 · 内容键名 <span className="text-2xs text-ink-muted">必选</span>
                        </label>
                        <input
                          id="nested-content-input"
                          type="text"
                          value={mapping.content_field}
                          onChange={(e) => updateMappingField({ content_field: e.target.value })}
                          className="h-8 w-[220px] rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                        />
                      </div>
                    </>
                  ) : (
                    <>
                      <MapFieldRow
                        id="role-field"
                        targetLabel="角色字段"
                        required
                        value={mapping.role_field}
                        options={availableFields}
                        autoDetected={Boolean(suggest && !suggest.requires_manual)}
                        onChange={(v) => updateMappingField({ role_field: v })}
                      />
                      <MapFieldRow
                        id="content-field"
                        targetLabel="内容字段"
                        required
                        value={mapping.content_field}
                        options={availableFields}
                        autoDetected={Boolean(suggest && !suggest.requires_manual)}
                        onChange={(v) => updateMappingField({ content_field: v })}
                      />
                      <MapFieldRow
                        id="turn-field"
                        targetLabel="轮次序号字段"
                        value={mapping.turn_field ?? ''}
                        options={availableFields}
                        autoDetected={Boolean(mapping.turn_field)}
                        onChange={(v) => updateMappingField({ turn_field: v || null })}
                      />
                    </>
                  )}

                  <MapFieldRow
                    id="ts-field"
                    targetLabel="时间戳字段"
                    value={mapping.timestamp_field ?? ''}
                    options={availableFields}
                    autoDetected={Boolean(mapping.timestamp_field)}
                    onChange={(v) => updateMappingField({ timestamp_field: v || null })}
                  />
                </div>

                <div className="flex items-center justify-between">
                  <span className="text-xs text-ink-muted">
                    修改字段后需重新生成预览以统计坏行与渲染前 5 条会话
                  </span>
                  <button
                    type="button"
                    disabled={!canProceedStep2 || busy}
                    aria-disabled={!canProceedStep2 || busy}
                    onClick={() => void runPreview(dataset.dataset_id, mapping)}
                    className={`inline-flex h-8 items-center rounded-sm border px-4 text-sm font-medium transition-colors duration-fast ${
                      !canProceedStep2 || busy
                        ? 'border-line bg-surface-sunken text-ink-disabled'
                        : 'border-line-strong bg-surface text-ink hover:bg-surface-hover'
                    }`}
                  >
                    {busy ? '正在校验...' : '生成预览与校验'}
                  </button>
                </div>

                {preview ? (
                  <div className="space-y-6 border-t border-line pt-6">
                    {/* 坏行统计与原文片段（01 §15 F1：预览页直接展示，不用 toast 一句带过） */}
                    <div className="rounded-md border border-line bg-surface p-5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="text-sm text-ink tabular-nums">
                          共扫描 <span className="font-semi">{formatNumber(preview.row_total)}</span>{' '}
                          行 · 有效会话{' '}
                          <span className="font-semi">{formatNumber(preview.valid_conversations)}</span>{' '}
                          条 · 跳过坏行{' '}
                          <span className="font-semi">{formatNumber(preview.row_skipped)}</span> 行
                        </div>
                        {preview.time_range ? (
                          <span className="font-mono text-2xs text-ink-muted">
                            时间跨度：{formatDateTime(preview.time_range[0])} 至{' '}
                            {formatDateTime(preview.time_range[1])}
                          </span>
                        ) : null}
                      </div>

                      {preview.row_skipped > 0 ? (
                        <div className="mt-4 space-y-3 border-t border-line pt-4">
                          <div className="flex flex-wrap gap-2">
                            {Object.entries(preview.skip_reasons).map(([reason, count]) => (
                              <StatusBadge key={reason} variant="warn">
                                {REASON_LABELS[reason] ?? reason}：{formatNumber(count)} 条
                              </StatusBadge>
                            ))}
                          </div>
                          {preview.parse_errors.length > 0 ? (
                            <div className="space-y-1.5">
                              <p className="text-xs text-ink-muted">
                                前 {preview.parse_errors.length} 条坏行原文片段：
                              </p>
                              <ul className="space-y-1">
                                {preview.parse_errors.map((errItem) => (
                                  <li
                                    key={`${errItem.line}-${errItem.reason}`}
                                    className="rounded-xs bg-surface-sunken px-3 py-1.5 font-mono text-2xs text-ink-muted"
                                  >
                                    <span className="text-ink tabular-nums">第 {errItem.line} 行</span>{' '}
                                    [{REASON_LABELS[errItem.reason] ?? errItem.reason}]：
                                    {errItem.snippet}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          ) : null}
                        </div>
                      ) : null}
                    </div>

                    {/* 5 条渲染预览 */}
                    <div>
                      <h3 className="mb-3 text-base font-medium text-ink">
                        前 {preview.preview.length} 条会话渲染预览
                      </h3>
                      <ConversationPreview items={preview.preview} />
                    </div>
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* ── 第 3 步：脱敏预览 ── */}
            {step === 3 && dataset ? (
              <section className="space-y-6">
                <div>
                  <h2 className="font-display text-lg font-medium text-ink">脱敏预览</h2>
                  <p className="mt-1 text-sm text-ink-muted">
                    确认敏感信息替换规则后再写入数据库；预览直接基于上传文件流计算，原文不落库
                  </p>
                </div>

                {redactionPreview ? (
                  <DesensitizeDiff
                    items={redactionPreview.items}
                    stats={redactionPreview.stats}
                    scannedConversations={redactionPreview.scanned_conversations}
                    totalHits={redactionPreview.total_hits}
                  />
                ) : (
                  <div className="rounded-md border border-line bg-surface p-6 text-sm text-ink-muted">
                    正在计算脱敏预览...
                  </div>
                )}

                {/* 内置与自定义规则开关表（04 §4.2） */}
                {redactionRules ? (
                  <div className="overflow-hidden rounded-sm border border-line bg-surface">
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                          <th className="px-4 font-medium">规则</th>
                          <th className="px-4 font-medium">占位符</th>
                          <th className="px-4 font-medium">开关</th>
                          <th className="px-4 text-right font-medium">本期命中</th>
                          <th className="px-4 font-medium">说明</th>
                        </tr>
                      </thead>
                      <tbody>
                        {redactionRules.map((rule) => {
                          const stat = redactionPreview?.stats.find((s) => s.rule_id === rule.id);
                          return (
                            <tr
                              key={rule.id}
                              className="h-12 border-b border-line text-sm last:border-b-0"
                            >
                              <td className="px-4 font-medium text-ink">{rule.name}</td>
                              <td className="px-4 font-mono text-xs text-ink-muted">
                                {rule.placeholder}
                              </td>
                              <td className="px-4">
                                <button
                                  type="button"
                                  role="switch"
                                  aria-checked={rule.enabled}
                                  disabled={busy}
                                  onClick={() => void handleToggleRule(rule.id)}
                                  className={`inline-flex h-6 w-11 items-center rounded-sm border px-0.5 transition-colors duration-fast ${
                                    rule.enabled
                                      ? 'justify-end border-accent bg-accent'
                                      : 'justify-start border-line-strong bg-surface-sunken'
                                  }`}
                                >
                                  <span
                                    className={`h-4 w-4 rounded-xs ${
                                      rule.enabled ? 'bg-ink-inverse' : 'bg-ink-muted'
                                    }`}
                                  />
                                </button>
                              </td>
                              <td className="px-4 text-right text-ink tabular-nums">
                                {formatNumber(stat?.hit_count ?? 0)}
                              </td>
                              <td className="px-4 text-xs text-ink-muted">
                                <div className="flex items-center justify-between gap-2">
                                  <span>{rule.warning ?? (rule.builtin ? '内置规则' : '自定义正则')}</span>
                                  {!rule.builtin ? (
                                    <button
                                      type="button"
                                      onClick={() => void handleRemoveCustomRule(rule.id)}
                                      className="text-ink-muted hover:text-danger"
                                      title="删除规则"
                                    >
                                      <Trash2 className="h-3.5 w-3.5" />
                                    </button>
                                  ) : null}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : null}

                {/* 自定义正则实时预览 */}
                <div className="rounded-md border border-line bg-surface p-5">
                  <h3 className="text-sm font-medium text-ink">添加自定义脱敏正则</h3>
                  <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-[160px_1fr_140px_auto]">
                    <input
                      type="text"
                      placeholder="规则名称（如 员工号）"
                      value={customName}
                      onChange={(e) => setCustomName(e.target.value)}
                      className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                    />
                    <input
                      type="text"
                      placeholder="正则表达式（如 \bEMP\d{6}\b）"
                      value={customRegex}
                      onChange={(e) => setCustomRegex(e.target.value)}
                      className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                    />
                    <input
                      type="text"
                      placeholder="[员工号]"
                      value={customPlaceholder}
                      onChange={(e) => setCustomPlaceholder(e.target.value)}
                      className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                    />
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => void handleTestCustomRegex()}
                        className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-sm text-ink hover:bg-surface-hover"
                      >
                        测试正则
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleAddCustomRule()}
                        className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface-sunken px-3 text-sm font-medium text-ink hover:bg-surface-hover"
                      >
                        加入本次
                      </button>
                    </div>
                  </div>
                  {customTestInfo ? (
                    <div className="mt-3 text-xs">
                      {customTestInfo.valid ? (
                        <span className="text-ink-muted tabular-nums">
                          实时预览：{formatNumber(customTestInfo.hitCount)} 处命中
                          {customTestInfo.samples.length > 0
                            ? `（示例：${customTestInfo.samples.join('、')}）`
                            : ''}
                        </span>
                      ) : (
                        <span className="text-danger">{customTestInfo.error}</span>
                      )}
                    </div>
                  ) : null}
                </div>
              </section>
            ) : null}

            {/* ── 第 4 步：采样与确认入库 ── */}
            {step === 4 && dataset ? (
              <section className="space-y-6">
                <div>
                  <h2 className="font-display text-lg font-medium text-ink">采样与入库配置</h2>
                  <p className="mt-1 text-sm text-ink-muted">
                    选择本次写入数据库的样本范围（支持全量或均匀水塘随机抽样）
                  </p>
                </div>

                {commitResult ? (
                  <div className="rounded-md border border-line bg-surface p-6">
                    <div className="flex items-center justify-between">
                      <h3 className="font-display text-lg font-medium text-ink">导入完成</h3>
                      <StatusBadge variant="success">已入库</StatusBadge>
                    </div>
                    <p className="mt-3 text-base text-ink tabular-nums">
                      已写入 {formatNumber(commitResult.committed_conversations)} 条会话（共{' '}
                      {formatNumber(commitResult.committed_messages)} 条消息），脱敏替换{' '}
                      {formatNumber(commitResult.total_redactions)} 处，跳过坏行{' '}
                      {formatNumber(commitResult.row_skipped)} 行。
                    </p>
                    {commitResult.redaction_stats.length > 0 ? (
                      <div className="mt-3 flex flex-wrap gap-3 text-xs text-ink-muted tabular-nums">
                        {commitResult.redaction_stats
                          .filter((s) => s.enabled)
                          .map((s) => (
                            <span key={s.rule_id}>
                              {s.name}：{formatNumber(s.hit_count)} 处
                            </span>
                          ))}
                      </div>
                    ) : null}
                    <div className="mt-6 flex flex-wrap gap-3">
                      <button
                        type="button"
                        disabled={busy}
                        aria-disabled={busy}
                        onClick={() => void handleStartAnalysis()}
                        className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-disabled"
                      >
                        {busy ? '正在启动...' : '立即发起打标分析'}
                      </button>
                      <Link
                        href="/datasets"
                        className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                      >
                        查看数据集列表
                      </Link>
                      <button
                        type="button"
                        onClick={() => {
                          reset();
                          setMaxReachedStep(1);
                          setErrorMsg(null);
                        }}
                        className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                      >
                        继续导入其他日志
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-5">
                    {/* 04 §4.2 前置 4 张 2×2 分析模板单选卡片 */}
                    <div className="space-y-3 rounded-md border border-line bg-surface p-6">
                      <div>
                        <h3 className="text-base font-medium text-ink">这次分析想回答什么</h3>
                        <p className="mt-0.5 text-xs text-ink-muted">
                          模板自动预置流水线截止阶段并联动预估费用与耗时，后续也可随时调整。
                        </p>
                      </div>
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {ANALYSIS_TEMPLATES.map((tpl) => {
                          const active = templateKey === tpl.key;
                          return (
                            <button
                              key={tpl.key}
                              type="button"
                              aria-pressed={active}
                              onClick={() => {
                                setTemplateKey(tpl.key);
                                if (tpl.key !== 'custom') {
                                  setMaxStage(tpl.maxStage);
                                }
                              }}
                              className={`min-h-[96px] rounded-md border p-4 text-left transition-colors duration-fast ${
                                active
                                  ? 'border-accent bg-surface-selected'
                                  : 'border-line bg-surface hover:border-line-strong'
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-sm font-medium text-ink">{tpl.title}</span>
                                <span
                                  className={`h-2.5 w-2.5 rounded-full border ${
                                    active
                                      ? 'border-accent bg-accent'
                                      : 'border-line-strong bg-surface'
                                  }`}
                                  aria-hidden="true"
                                />
                              </div>
                              <p className="mt-1.5 text-xs leading-5 text-ink-muted">{tpl.desc}</p>
                              <p className="mt-1.5 text-2xs text-accent tabular-nums">
                                {tpl.estimateHint}
                              </p>
                            </button>
                          );
                        })}
                      </div>

                      {templateKey === 'custom' ? (
                        <label className="block max-w-sm pt-2 text-xs font-medium text-ink">
                          自定义截止阶段
                          <select
                            value={maxStage}
                            onChange={(e) => setMaxStage(e.target.value as AnalysisMaxStage)}
                            className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                          >
                            <option value="label">仅打标（label）</option>
                            <option value="name">打标 + 聚类与命名（name）</option>
                            <option value="score">含机会分与需求卡片（score）</option>
                            <option value="evalgen">全流程含回归评测集（evalgen）</option>
                          </select>
                        </label>
                      ) : null}
                    </div>

                    <div className="space-y-4 rounded-md border border-line bg-surface p-6">
                      <div className="space-y-3">
                        <label className="flex cursor-pointer items-center gap-3 text-base text-ink">
                          <input
                            type="radio"
                            name="sample-mode"
                            checked={sampleMode === 'full'}
                            onChange={() => setSampleMode('full')}
                          />
                          <span className="tabular-nums">
                            全量导入（{formatNumber(preview?.valid_conversations ?? 0)} 条有效会话）
                          </span>
                        </label>

                        <div className="flex flex-wrap items-center gap-3">
                          <label className="flex cursor-pointer items-center gap-3 text-base text-ink">
                            <input
                              type="radio"
                              name="sample-mode"
                              checked={sampleMode === 'random'}
                              onChange={() => setSampleMode('random')}
                            />
                            <span>随机采样</span>
                          </label>
                          <input
                            type="number"
                            min={1}
                            disabled={sampleMode !== 'random'}
                            aria-disabled={sampleMode !== 'random'}
                            value={sampleSize}
                            onChange={(e) => setSampleSize(Math.max(1, Number(e.target.value) || 1))}
                            className={`h-8 w-28 rounded-sm border px-2.5 text-sm tabular-nums ${
                              sampleMode === 'random'
                                ? 'border-line-strong bg-surface text-ink'
                                : 'border-line bg-surface-sunken text-ink-disabled'
                            }`}
                          />
                          <span className="text-sm text-ink-muted">条</span>
                        </div>
                      </div>

                      <div className="border-t border-line pt-4 text-xs text-ink-muted tabular-nums">
                        数据源：{dataset.name} · 扫描 {formatNumber(preview?.row_total ?? 0)} 行 · 跳过{' '}
                        {formatNumber(preview?.row_skipped ?? 0)} 行
                      </div>
                    </div>

                    {/* 分析参数与 20 条样本 Token 实测预估卡片 */}
                    <div className="space-y-4 rounded-md border border-line bg-surface p-6">
                      <div className="flex items-center justify-between gap-4">
                        <div>
                          <h3 className="text-base font-medium text-ink">分析预算与耗时预估</h3>
                          <p className="mt-0.5 text-xs text-ink-muted">
                            基于前 20 条脱敏会话实测 Token 估算（当前使用 Prompt {promptVersion}）
                          </p>
                        </div>
                        {estimating ? (
                          <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                            估算中
                          </span>
                        ) : null}
                      </div>

                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <label className="block text-xs font-medium text-ink">
                          Prompt 模板版本
                          <select
                            value={promptVersion}
                            onChange={(e) => setPromptVersion(e.target.value)}
                            className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                          >
                            <option value="v0.5">v0.5（推荐 · 修复工具/知识召回与全边界校准）</option>
                            <option value="v0.4">v0.4（强化拒答与边界校准）</option>
                            <option value="v0.3">v0.3（对齐校准版）</option>
                            <option value="v0.2">v0.2（加严证据规则）</option>
                            <option value="v0.1">v0.1（初版）</option>
                          </select>
                        </label>

                        <label className="block text-xs font-medium text-ink">
                          预算保护上限（元）
                          <input
                            type="number"
                            min={1}
                            step="1"
                            value={budgetCap}
                            onChange={(e) =>
                              setBudgetCap(Math.max(1, Number.parseFloat(e.target.value) || 1))
                            }
                            className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                          />
                        </label>
                      </div>

                      {estimate ? (
                        <div className="rounded-sm border border-line bg-surface-sunken p-4 space-y-2.5">
                          <div className="grid grid-cols-3 gap-4 text-sm tabular-nums">
                            <div>
                              <div className="text-xs text-ink-muted">预计会话数</div>
                              <div className="mt-0.5 font-semi text-ink">
                                {formatNumber(estimate.conversation_count)} 条
                              </div>
                            </div>
                            <div>
                              <div className="text-xs text-ink-muted">预计耗时</div>
                              <div className="mt-0.5 font-semi text-ink">
                                {formatDurationZh(estimate.duration_sec)}
                              </div>
                            </div>
                            <div>
                              <div className="text-xs text-ink-muted">预计费用</div>
                              <div className="mt-0.5 font-semi text-ink">
                                ¥{estimate.cost.toFixed(2)}
                              </div>
                            </div>
                          </div>
                          <div className="border-t border-line pt-2 text-xs text-ink-muted tabular-nums">
                            模型：{estimate.model} · 单条均值约 {estimate.avg_input_tokens} 输入 /{' '}
                            {estimate.avg_output_tokens} 输出 tokens
                          </div>
                        </div>
                      ) : (
                        <p className="text-xs text-ink-muted">
                          {effectiveSampleCount <= 0
                            ? '当前没有可分析的有效会话。'
                            : '正在计算预算估算…'}
                        </p>
                      )}
                    </div>
                  </div>
                )}
              </section>
            ) : null}
          </div>
        </div>
      </div>

      {/* 底部粘性操作条 72px（04 §4.2，每屏仅此处一个深墨蓝填充主按钮） */}
      {!commitResult ? (
        <div className="sticky bottom-0 z-header border-t border-line bg-paper">
          <div className="mx-auto flex h-[72px] w-full max-w-content-max items-center justify-end gap-3 px-6 xl:px-10">
            {step > 1 ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => setStep((step - 1) as ImportStep)}
                className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
              >
                上一步
              </button>
            ) : null}

            {step === 1 ? (
              <button
                type="button"
                disabled={!dataset || busy}
                aria-disabled={!dataset || busy}
                onClick={() => void handleNextFromStep1()}
                className={`inline-flex h-9 items-center rounded-sm px-5 text-sm font-medium transition-colors duration-fast ${
                  !dataset || busy
                    ? 'bg-surface-sunken text-ink-disabled'
                    : 'bg-accent text-ink-inverse hover:bg-accent-hover active:bg-accent-pressed'
                }`}
              >
                继续，映射字段
              </button>
            ) : null}

            {step === 2 ? (
              <button
                type="button"
                disabled={!canProceedStep2 || busy}
                aria-disabled={!canProceedStep2 || busy}
                onClick={() => void handleNextFromStep2()}
                className={`inline-flex h-9 items-center rounded-sm px-5 text-sm font-medium transition-colors duration-fast ${
                  !canProceedStep2 || busy
                    ? 'bg-surface-sunken text-ink-disabled'
                    : 'bg-accent text-ink-inverse hover:bg-accent-hover active:bg-accent-pressed'
                }`}
              >
                继续，预览脱敏
              </button>
            ) : null}

            {step === 3 ? (
              <button
                type="button"
                disabled={busy}
                onClick={() => setStep(4)}
                className="inline-flex h-9 items-center rounded-sm bg-accent px-5 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover active:bg-accent-pressed"
              >
                继续，设置采样
              </button>
            ) : null}

            {step === 4 ? (
              <>
                <button
                  type="button"
                  disabled={busy}
                  aria-disabled={busy}
                  onClick={() => void handleCommit()}
                  className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover disabled:cursor-not-allowed disabled:border-line disabled:bg-surface-sunken disabled:text-ink-disabled"
                >
                  仅导入数据集
                </button>
                <button
                  type="button"
                  disabled={busy || effectiveSampleCount <= 0}
                  aria-disabled={busy || effectiveSampleCount <= 0}
                  onClick={() => void handleStartAnalysis()}
                  className={`inline-flex h-9 items-center rounded-sm px-5 text-sm font-medium transition-colors duration-fast tabular-nums ${
                    busy || effectiveSampleCount <= 0
                      ? 'bg-surface-sunken text-ink-disabled'
                      : 'bg-accent text-ink-inverse hover:bg-accent-hover active:bg-accent-pressed'
                  }`}
                >
                  {busy
                    ? '正在启动分析...'
                    : `开始分析 · ¥${estimate ? estimate.cost.toFixed(2) : '0.00'}`}
                </button>
              </>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
