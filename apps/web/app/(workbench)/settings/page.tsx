'use client';

import { useCallback, useEffect, useState } from 'react';
import { Trash2 } from 'lucide-react';
import { EmptyBlock } from '@/components/primitives/empty-block';
import type { RedactionRuleConfig } from '@/lib/api/datasets';
import {
  getSettings,
  updateSettings,
  validateCustomRegex,
  type AppSettingsPayload,
  type ClusteringConfig,
  type ModelPricing,
  type ModelRoutingConfig,
  type ScoringSettings,
} from '@/lib/api/settings';
import { formatNumber } from '@/lib/format';

type SettingsSection = 'models' | 'pricing' | 'weights' | 'redaction' | 'clustering';

const SECTIONS: { key: SettingsSection; label: string }[] = [
  { key: 'models', label: '模型映射' },
  { key: 'pricing', label: '价目表' },
  { key: 'weights', label: '默认权重' },
  { key: 'redaction', label: '脱敏规则' },
  { key: 'clustering', label: '聚类参数' },
];

const DEFAULT_ROUTING: ModelRoutingConfig = {
  provider: 'mock',
  cheap: 'deepseek-chat',
  strong: 'qwen-plus',
  judge: 'qwen-plus',
  base_url: '',
  requests_per_minute: 1200,
};

const DEFAULT_PRICING: Record<string, ModelPricing> = {
  'deepseek-chat': { in_per_1m: 2.0, out_per_1m: 8.0 },
  'qwen-plus': { in_per_1m: 4.0, out_per_1m: 12.0 },
  mock: { in_per_1m: 2.0, out_per_1m: 8.0 },
};

const DEFAULT_CLUSTERING: ClusteringConfig = {
  embedding_provider: 'auto',
  embedding_model: 'BAAI/bge-m3',
  batch_size: 32,
  random_state: 42,
  umap_threshold: 3000,
  umap_n_components: 5,
  min_cluster_size_ratio: 0.005,
  min_cluster_size_floor: 10,
  min_samples: 5,
  tail_share_threshold: 0.005,
  max_named_clusters: 60,
};

const DEFAULT_SCORING: ScoringSettings = {
  active_profile: '均衡',
  profiles: [
    { name: '均衡', w1: 1.0, w2: 1.0, w3: 1.0, w4: 1.0 },
    { name: '重失败', w1: 0.8, w2: 1.5, w3: 1.0, w4: 1.0 },
    { name: '重不满', w1: 0.8, w2: 1.0, w3: 1.0, w4: 1.6 },
    { name: '重价值', w1: 0.8, w2: 1.0, w3: 1.6, w4: 1.0 },
  ],
  category_value_weights: {
    售后退款: 4.0,
    订单物流: 3.5,
    发票税务: 3.0,
    账户安全: 4.0,
    技术研发: 3.5,
    优惠活动: 2.5,
    产品咨询: 3.0,
  },
};

export default function SettingsPage() {
  const [section, setSection] = useState<SettingsSection>('redaction');
  const [rules, setRules] = useState<RedactionRuleConfig[]>([]);
  const [modelRouting, setModelRouting] = useState<ModelRoutingConfig>(DEFAULT_ROUTING);
  const [pricing, setPricing] = useState<Record<string, ModelPricing>>(DEFAULT_PRICING);
  const [defaultBudgetCap, setDefaultBudgetCap] = useState<number>(60);
  const [clustering, setClustering] = useState<ClusteringConfig>(DEFAULT_CLUSTERING);
  const [scoring, setScoring] = useState<ScoringSettings>(DEFAULT_SCORING);
  const [newCategoryName, setNewCategoryName] = useState('');
  const [newCategoryWeight, setNewCategoryWeight] = useState('3.0');

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  // 自定义脱敏正则状态
  const [newName, setNewName] = useState('');
  const [newRegex, setNewRegex] = useState('');
  const [newPlaceholder, setNewPlaceholder] = useState('');
  const [testResult, setTestResult] = useState<{
    valid: boolean;
    hitCount: number;
    samples: string[];
    error: string | null;
  } | null>(null);

  // 新增价目表行状态
  const [newModelName, setNewModelName] = useState('');
  const [newModelInPrice, setNewModelInPrice] = useState('2.0');
  const [newModelOutPrice, setNewModelOutPrice] = useState('8.0');

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setErrorBanner(null);
    try {
      const data = await getSettings();
      setRules(data.redaction_rules);
      setModelRouting(data.model_routing ?? DEFAULT_ROUTING);
      setPricing(data.pricing ?? DEFAULT_PRICING);
      setDefaultBudgetCap(data.default_budget_cap ?? 60);
      setClustering(data.clustering ?? DEFAULT_CLUSTERING);
      setScoring(data.scoring ?? DEFAULT_SCORING);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '没能加载设置项');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const reqSection = new URLSearchParams(window.location.search).get('section');
    if (reqSection && SECTIONS.some((s) => s.key === reqSection)) {
      setSection(reqSection as SettingsSection);
    }
  }, []);

  const persistFullSettings = async (
    patch: Partial<AppSettingsPayload>,
    successMessage: string,
  ) => {
    setSaving(true);
    setErrorBanner(null);
    setSavedMsg(null);
    try {
      const payload: AppSettingsPayload = {
        redaction_rules: patch.redaction_rules ?? rules,
        model_routing: patch.model_routing ?? modelRouting,
        pricing: patch.pricing ?? pricing,
        default_budget_cap: patch.default_budget_cap ?? defaultBudgetCap,
        clustering: patch.clustering ?? clustering,
        scoring: patch.scoring ?? scoring,
      };
      const updated = await updateSettings(payload);
      setRules(updated.redaction_rules);
      setModelRouting(updated.model_routing);
      setPricing(updated.pricing);
      setDefaultBudgetCap(updated.default_budget_cap);
      setClustering(updated.clustering ?? DEFAULT_CLUSTERING);
      setScoring(updated.scoring ?? DEFAULT_SCORING);
      setSavedMsg(successMessage);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '保存设置失败');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveRules = async (nextRules: RedactionRuleConfig[]) => {
    await persistFullSettings(
      { redaction_rules: nextRules },
      '脱敏规则已保存，新导入任务将默认应用此规则集。',
    );
  };

  const handleTestRegex = async () => {
    setTestResult(null);
    try {
      const res = await validateCustomRegex({
        name: newName.trim() || '自定义规则',
        regex: newRegex,
        placeholder: newPlaceholder.trim() || '[自定义]',
      });
      setTestResult({
        valid: res.valid,
        hitCount: res.hit_count,
        samples: res.sample_matches,
        error: res.error,
      });
    } catch (err) {
      setTestResult({
        valid: false,
        hitCount: 0,
        samples: [],
        error: err instanceof Error ? err.message : '校验失败',
      });
    }
  };

  const handleAddRule = async () => {
    setErrorBanner(null);
    if (!newName.trim() || !newRegex.trim() || !newPlaceholder.trim()) {
      setErrorBanner('请完整填写规则名称、正则表达式与占位符。');
      return;
    }
    const check = await validateCustomRegex({
      name: newName.trim(),
      regex: newRegex,
      placeholder: newPlaceholder.trim(),
    });
    if (!check.valid) {
      setErrorBanner(`脱敏规则无法保存：${check.error ?? '正则校验未通过'}`);
      return;
    }
    const nextRules: RedactionRuleConfig[] = [
      ...rules,
      {
        id: `custom_${Date.now()}`,
        name: newName.trim(),
        regex: newRegex,
        placeholder: newPlaceholder.trim(),
        enabled: true,
        order: 100 + rules.length,
        builtin: false,
      },
    ];
    setNewName('');
    setNewRegex('');
    setNewPlaceholder('');
    setTestResult(null);
    await handleSaveRules(nextRules);
  };

  const handleAddPricingRow = () => {
    setErrorBanner(null);
    const key = newModelName.trim();
    const inP = Number.parseFloat(newModelInPrice);
    const outP = Number.parseFloat(newModelOutPrice);
    if (!key) {
      setErrorBanner('请填写模型标识名称。');
      return;
    }
    if (!Number.isFinite(inP) || inP < 0 || !Number.isFinite(outP) || outP < 0) {
      setErrorBanner('输入和输出单价必须是非负数字。');
      return;
    }
    setPricing((prev) => ({
      ...prev,
      [key]: { in_per_1m: inP, out_per_1m: outP },
    }));
    setNewModelName('');
  };

  return (
    <div className="mx-auto w-full max-w-content-max px-6 py-8 xl:px-10">
      <header className="flex min-h-[72px] items-center justify-between border-b border-line pb-4">
        <div>
          <h1 className="font-display text-xl font-semi text-ink">设置</h1>
          <p className="mt-1 text-sm text-ink-muted">模型映射、价目表、脱敏规则与聚类参数</p>
        </div>
      </header>

      {/* 04 §4.10：左侧 200px sticky 子导航 + 右侧 max 760 表单区 */}
      <div className="mt-8 grid grid-cols-[200px_minmax(0,760px)] gap-10">
        <nav className="sticky top-8 self-start" aria-label="设置分区">
          <ul className="space-y-1">
            {SECTIONS.map((item) => {
              const active = section === item.key;
              return (
                <li key={item.key}>
                  <button
                    type="button"
                    onClick={() => {
                      setSection(item.key);
                      setErrorBanner(null);
                      setSavedMsg(null);
                    }}
                    className={`relative flex h-9 w-full items-center rounded-sm px-3 text-left text-sm transition-colors duration-fast ${
                      active
                        ? 'bg-surface-selected font-medium text-ink before:absolute before:bottom-1.5 before:left-0 before:top-1.5 before:w-[3px] before:bg-ink'
                        : 'text-ink-muted hover:bg-surface-hover hover:text-ink'
                    }`}
                  >
                    {item.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="min-w-0 space-y-6">
          {/* 04 §4.10：错误时仅在分区顶部显示 40px 提示条，不弹窗 */}
          {errorBanner ? (
            <div
              role="alert"
              className="flex min-h-[40px] items-center justify-between rounded-sm border border-danger bg-danger-wash px-4 py-2 text-sm text-danger"
            >
              <span>{errorBanner}</span>
              <button
                type="button"
                onClick={() => setErrorBanner(null)}
                className="ml-4 text-xs font-medium underline"
              >
                关闭
              </button>
            </div>
          ) : null}

          {savedMsg ? (
            <div className="rounded-sm border border-line bg-success-wash px-4 py-2 text-sm text-success">
              {savedMsg}
            </div>
          ) : null}

          {section === 'models' ? (
            <section className="space-y-6">
              <div>
                <h2 className="font-display text-lg font-medium text-ink">模型映射</h2>
                <p className="mt-1 text-sm text-ink-muted">
                  为打标（cheap）、归纳（strong）和校准裁判（judge）分配模型；未配置外部 API 密钥时可使用离线演示 Provider。
                </p>
              </div>

              {loading ? (
                <div className="h-64 rounded-md bg-surface-sunken" />
              ) : (
                <div className="space-y-5 rounded-md border border-line bg-surface p-6">
                  <div>
                    <div className="text-xs font-medium text-ink">默认 Provider</div>
                    <div className="mt-2 flex flex-wrap gap-4">
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="radio"
                          name="llm-provider"
                          checked={modelRouting.provider === 'mock'}
                          onChange={() =>
                            setModelRouting((prev) => ({ ...prev, provider: 'mock' }))
                          }
                        />
                        <span>Mock 离线演示（零费用、确定性回归）</span>
                      </label>
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="radio"
                          name="llm-provider"
                          checked={modelRouting.provider === 'openai_compatible'}
                          onChange={() =>
                            setModelRouting((prev) => ({
                              ...prev,
                              provider: 'openai_compatible',
                            }))
                          }
                        />
                        <span>OpenAI 兼容接口（需配置 LLM_API_KEY）</span>
                      </label>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                    <label className="block text-xs font-medium text-ink">
                      打标模型（cheap）
                      <input
                        type="text"
                        value={modelRouting.cheap}
                        onChange={(e) =>
                          setModelRouting((prev) => ({ ...prev, cheap: e.target.value }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                    </label>
                    <label className="block text-xs font-medium text-ink">
                      归纳模型（strong）
                      <input
                        type="text"
                        value={modelRouting.strong}
                        onChange={(e) =>
                          setModelRouting((prev) => ({ ...prev, strong: e.target.value }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                    </label>
                    <label className="block text-xs font-medium text-ink">
                      校准裁判（judge）
                      <input
                        type="text"
                        value={modelRouting.judge}
                        onChange={(e) =>
                          setModelRouting((prev) => ({ ...prev, judge: e.target.value }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                    </label>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                    <label className="block text-xs font-medium text-ink sm:col-span-2">
                      接口 Base URL（可选，留空读取环境变量 LLM_BASE_URL）
                      <input
                        type="text"
                        placeholder="https://api.deepseek.com/v1"
                        value={modelRouting.base_url}
                        onChange={(e) =>
                          setModelRouting((prev) => ({ ...prev, base_url: e.target.value }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                    </label>
                    <label className="block text-xs font-medium text-ink">
                      每分钟请求上限（RPM）
                      <input
                        type="number"
                        min={10}
                        max={60000}
                        value={modelRouting.requests_per_minute}
                        onChange={(e) =>
                          setModelRouting((prev) => ({
                            ...prev,
                            requests_per_minute: Math.max(
                              10,
                              Number.parseInt(e.target.value, 10) || 1200,
                            ),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>
                  </div>

                  <div className="max-w-xs">
                    <label className="block text-xs font-medium text-ink">
                      新建任务默认预算上限（元）
                      <input
                        type="number"
                        min={1}
                        step="1"
                        value={defaultBudgetCap}
                        onChange={(e) =>
                          setDefaultBudgetCap(Math.max(1, Number.parseFloat(e.target.value) || 60))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>
                  </div>

                  <div className="pt-2">
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() =>
                        void persistFullSettings(
                          { model_routing: modelRouting, default_budget_cap: defaultBudgetCap },
                          '模型映射与默认预算已保存。',
                        )
                      }
                      className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                    >
                      {saving ? '保存中...' : '保存模型配置'}
                    </button>
                  </div>
                </div>
              )}
            </section>
          ) : section === 'pricing' ? (
            <section className="space-y-6">
              <div>
                <h2 className="font-display text-lg font-medium text-ink">价目表</h2>
                <p className="mt-1 text-sm text-ink-muted">
                  配置各模型的输入与输出单价（人民币元 / 1M tokens），用于「预估费用」和「已花金额」核算。
                </p>
              </div>

              {loading ? (
                <div className="h-56 rounded-md bg-surface-sunken" />
              ) : (
                <>
                  <div className="overflow-hidden rounded-sm border border-line bg-surface">
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                          <th className="px-4 font-medium">模型</th>
                          <th className="px-4 font-medium">输入单价（¥ / 1M tokens）</th>
                          <th className="px-4 font-medium">输出单价（¥ / 1M tokens）</th>
                          <th className="px-4 text-right font-medium">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {Object.entries(pricing).map(([modelKey, item]) => (
                          <tr
                            key={modelKey}
                            className="h-[52px] border-b border-line text-sm last:border-b-0"
                          >
                            <td className="px-4 font-mono text-xs font-medium text-ink">
                              {modelKey}
                            </td>
                            <td className="px-4">
                              <input
                                type="number"
                                min={0}
                                step="0.1"
                                value={item.in_per_1m}
                                onChange={(e) => {
                                  const val = Math.max(0, Number.parseFloat(e.target.value) || 0);
                                  setPricing((prev) => ({
                                    ...prev,
                                    [modelKey]: { ...prev[modelKey], in_per_1m: val },
                                  }));
                                }}
                                className="h-8 w-28 rounded-sm border border-line-strong bg-surface px-2 text-sm text-ink tabular-nums"
                              />
                            </td>
                            <td className="px-4">
                              <input
                                type="number"
                                min={0}
                                step="0.1"
                                value={item.out_per_1m}
                                onChange={(e) => {
                                  const val = Math.max(0, Number.parseFloat(e.target.value) || 0);
                                  setPricing((prev) => ({
                                    ...prev,
                                    [modelKey]: { ...prev[modelKey], out_per_1m: val },
                                  }));
                                }}
                                className="h-8 w-28 rounded-sm border border-line-strong bg-surface px-2 text-sm text-ink tabular-nums"
                              />
                            </td>
                            <td className="px-4 text-right">
                              {modelKey !== 'mock' ? (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setPricing((prev) => {
                                      const copy = { ...prev };
                                      delete copy[modelKey];
                                      return copy;
                                    })
                                  }
                                  className="text-ink-muted hover:text-danger"
                                  title="删除价目"
                                >
                                  <Trash2 className="inline h-3.5 w-3.5" />
                                </button>
                              ) : (
                                <span className="text-xs text-ink-muted">基准</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() =>
                        void persistFullSettings({ pricing }, '模型价目表已保存。')
                      }
                      className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                    >
                      {saving ? '保存中...' : '保存价目表'}
                    </button>
                  </div>

                  <div className="rounded-md border border-line bg-surface p-5">
                    <h3 className="text-sm font-medium text-ink">新增模型价目</h3>
                    <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_130px_130px_auto]">
                      <input
                        type="text"
                        placeholder="模型名称（如 gpt-4o-mini）"
                        value={newModelName}
                        onChange={(e) => setNewModelName(e.target.value)}
                        className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                      <input
                        type="number"
                        min={0}
                        step="0.1"
                        placeholder="输入单价"
                        value={newModelInPrice}
                        onChange={(e) => setNewModelInPrice(e.target.value)}
                        className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                      <input
                        type="number"
                        min={0}
                        step="0.1"
                        placeholder="输出单价"
                        value={newModelOutPrice}
                        onChange={(e) => setNewModelOutPrice(e.target.value)}
                        className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                      <button
                        type="button"
                        onClick={handleAddPricingRow}
                        className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface-sunken px-3 text-sm font-medium text-ink hover:bg-surface-hover"
                      >
                        加入列表
                      </button>
                    </div>
                  </div>
                </>
              )}
            </section>
          ) : section === 'redaction' ? (
            <section className="space-y-6">
              <div>
                <h2 className="font-display text-lg font-medium text-ink">脱敏规则</h2>
                <p className="mt-1 text-sm text-ink-muted">
                  导入日志时即按顺序执行（长模式优先），原文不落库；切换后仅影响新导入数据集。
                </p>
              </div>

              {loading ? (
                <div className="space-y-2">
                  <div className="h-12 rounded-sm bg-surface-sunken" />
                  <div className="h-12 rounded-sm bg-surface-sunken" />
                  <div className="h-12 rounded-sm bg-surface-sunken" />
                  <div className="h-12 rounded-sm bg-surface-sunken" />
                </div>
              ) : (
                <>
                  <div className="overflow-hidden rounded-sm border border-line bg-surface">
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="h-10 border-b border-line bg-surface-sunken text-sm font-medium text-ink-muted">
                          <th className="px-4 font-medium">规则</th>
                          <th className="px-4 font-medium">占位符</th>
                          <th className="px-4 font-medium">默认开启</th>
                          <th className="px-4 font-medium">说明</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rules.map((rule) => (
                          <tr
                            key={rule.id}
                            className="h-[52px] border-b border-line text-sm last:border-b-0"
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
                                onClick={() =>
                                  setRules((prev) =>
                                    prev.map((r) =>
                                      r.id === rule.id ? { ...r, enabled: !r.enabled } : r,
                                    ),
                                  )
                                }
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
                            <td className="px-4 text-xs text-ink-muted">
                              <div className="flex items-center justify-between gap-2">
                                <span>
                                  {rule.warning ?? (rule.builtin ? '内置规则' : rule.regex)}
                                </span>
                                {!rule.builtin ? (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setRules((prev) => prev.filter((r) => r.id !== rule.id))
                                    }
                                    className="text-ink-muted hover:text-danger"
                                    title="移除"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                ) : null}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleSaveRules(rules)}
                      className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                    >
                      {saving ? '保存中...' : '保存'}
                    </button>
                  </div>

                  {/* 新增自定义规则 */}
                  <div className="rounded-md border border-line bg-surface p-5">
                    <h3 className="text-sm font-medium text-ink">新增自定义正则规则</h3>
                    <p className="mt-1 text-xs text-ink-muted">
                      保存前会自动校验正则语法，并在 100 条基准文本上测试命中数，避免误伤。
                    </p>
                    <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-[140px_1fr_120px]">
                      <input
                        type="text"
                        placeholder="名称（如 工号）"
                        value={newName}
                        onChange={(e) => setNewName(e.target.value)}
                        className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink"
                      />
                      <input
                        type="text"
                        placeholder="正则（如 \bEMP\d{6}\b）"
                        value={newRegex}
                        onChange={(e) => setNewRegex(e.target.value)}
                        className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                      <input
                        type="text"
                        placeholder="[工号]"
                        value={newPlaceholder}
                        onChange={(e) => setNewPlaceholder(e.target.value)}
                        className="h-8 rounded-sm border border-line-strong bg-surface px-2.5 font-mono text-sm text-ink"
                      />
                    </div>
                    <div className="mt-3 flex flex-wrap items-center gap-3">
                      <button
                        type="button"
                        onClick={() => void handleTestRegex()}
                        className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-sm text-ink hover:bg-surface-hover"
                      >
                        测试命中数
                      </button>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={() => void handleAddRule()}
                        className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface-sunken px-3 text-sm font-medium text-ink hover:bg-surface-hover"
                      >
                        添加并保存
                      </button>
                      {testResult ? (
                        <span
                          className={`text-xs tabular-nums ${
                            testResult.valid ? 'text-ink-muted' : 'text-danger'
                          }`}
                        >
                          {testResult.valid
                            ? `100 条基准样本命中 ${formatNumber(testResult.hitCount)} 次${
                                testResult.samples.length > 0
                                  ? `（${testResult.samples.join('、')}）`
                                  : ''
                              }`
                            : testResult.error}
                        </span>
                      ) : null}
                    </div>
                  </div>
                </>
              )}
            </section>
          ) : section === 'clustering' ? (
            <section className="space-y-6">
              <div>
                <h2 className="font-display text-lg font-medium text-ink">聚类参数</h2>
                <p className="mt-1 text-sm text-ink-muted">
                  配置向量化模型、HDBSCAN 密度粒度与可复现随机种子（新建任务时写入 jobs.config 锁定）。
                </p>
              </div>

              {loading ? (
                <div className="h-64 rounded-md bg-surface-sunken" />
              ) : (
                <div className="space-y-5 rounded-md border border-line bg-surface p-6">
                  <div>
                    <div className="text-xs font-medium text-ink">向量化后端策略</div>
                    <div className="mt-2 flex flex-wrap gap-4">
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="radio"
                          name="emb-provider"
                          checked={clustering.embedding_provider === 'auto'}
                          onChange={() =>
                            setClustering((prev) => ({ ...prev, embedding_provider: 'auto' }))
                          }
                        />
                        <span>自动（优先本地 BAAI/bge-m3，无权重时自动回退离线哈希向量）</span>
                      </label>
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="radio"
                          name="emb-provider"
                          checked={clustering.embedding_provider === 'local_fast'}
                          onChange={() =>
                            setClustering((prev) => ({
                              ...prev,
                              embedding_provider: 'local_fast',
                            }))
                          }
                        />
                        <span>确定性快速向量（local-ngram-256，零模型下载）</span>
                      </label>
                      <label className="flex cursor-pointer items-center gap-2 text-sm text-ink">
                        <input
                          type="radio"
                          name="emb-provider"
                          checked={clustering.embedding_provider === 'bge-m3'}
                          onChange={() =>
                            setClustering((prev) => ({ ...prev, embedding_provider: 'bge-m3' }))
                          }
                        />
                        <span>强制使用 BAAI/bge-m3（需安装 .[ml] 与模型权重）</span>
                      </label>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                    <label className="block text-xs font-medium text-ink">
                      随机种子（random_state）
                      <input
                        type="number"
                        min={0}
                        value={clustering.random_state}
                        onChange={(e) =>
                          setClustering((prev) => ({
                            ...prev,
                            random_state: Math.max(0, Number.parseInt(e.target.value, 10) || 42),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>

                    <label className="block text-xs font-medium text-ink">
                      最小簇下限（min_cluster_size）
                      <input
                        type="number"
                        min={2}
                        max={200}
                        value={clustering.min_cluster_size_floor}
                        onChange={(e) =>
                          setClustering((prev) => ({
                            ...prev,
                            min_cluster_size_floor: Math.max(
                              2,
                              Number.parseInt(e.target.value, 10) || 10,
                            ),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>

                    <label className="block text-xs font-medium text-ink">
                      核心样本阈值（min_samples）
                      <input
                        type="number"
                        min={1}
                        max={50}
                        value={clustering.min_samples}
                        onChange={(e) =>
                          setClustering((prev) => ({
                            ...prev,
                            min_samples: Math.max(1, Number.parseInt(e.target.value, 10) || 5),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>
                  </div>

                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                    <label className="block text-xs font-medium text-ink">
                      降维触发样本量（UMAP/SVD 阈值）
                      <input
                        type="number"
                        min={100}
                        value={clustering.umap_threshold}
                        onChange={(e) =>
                          setClustering((prev) => ({
                            ...prev,
                            umap_threshold: Math.max(
                              100,
                              Number.parseInt(e.target.value, 10) || 3000,
                            ),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>

                    <label className="block text-xs font-medium text-ink">
                      长尾收拢占比阈值（&lt; 归入「其他」）
                      <input
                        type="number"
                        min={0}
                        max={0.1}
                        step="0.001"
                        value={clustering.tail_share_threshold}
                        onChange={(e) =>
                          setClustering((prev) => ({
                            ...prev,
                            tail_share_threshold: Math.max(
                              0,
                              Math.min(0.1, Number.parseFloat(e.target.value) || 0.005),
                            ),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>

                    <label className="block text-xs font-medium text-ink">
                      LLM 命名上限（Top N 簇）
                      <input
                        type="number"
                        min={8}
                        max={200}
                        value={clustering.max_named_clusters}
                        onChange={(e) =>
                          setClustering((prev) => ({
                            ...prev,
                            max_named_clusters: Math.max(
                              8,
                              Math.min(200, Number.parseInt(e.target.value, 10) || 60),
                            ),
                          }))
                        }
                        className="mt-1.5 h-9 w-full rounded-sm border border-line-strong bg-surface px-2.5 text-sm text-ink tabular-nums"
                      />
                    </label>
                  </div>

                  <div className="pt-2">
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() =>
                        void persistFullSettings(
                          { clustering },
                          '聚类参数已保存，将应用于后续新发起的分析任务。',
                        )
                      }
                      className="inline-flex h-9 items-center rounded-sm border border-line-strong bg-surface px-4 text-sm font-medium text-ink transition-colors duration-fast hover:bg-surface-hover"
                    >
                      {saving ? '保存中...' : '保存聚类参数'}
                    </button>
                  </div>
                </div>
              )}
            </section>
          ) : section === 'weights' ? (
            <section className="rounded-md border border-line bg-surface p-6">
              <div className="border-b border-line pb-4">
                <h2 className="font-display text-lg font-medium text-ink">
                  默认权重与二级大类业务价值
                </h2>
                <p className="mt-1 text-xs text-ink-muted">
                  设置机会排序公式{' '}
                  <code className="font-mono text-ink">
                    share^w1 × failure_rate^w2 × value_weight^w3 × dsat_coeff^w4
                  </code>{' '}
                  的团队默认口径，以及各二级意图大类的业务价值系数（1–5）。
                </p>
              </div>

              {loading ? (
                <div className="py-10 text-sm text-ink-muted">正在加载权重配置...</div>
              ) : (
                <div className="mt-5 space-y-6">
                  <div>
                    <div className="mb-2 text-xs font-medium text-ink">当前团队默认口径</div>
                    <div className="space-y-2.5">
                      {scoring.profiles.map((prof, idx) => {
                        const isActive = scoring.active_profile === prof.name;
                        return (
                          <div
                            key={prof.name}
                            className={`rounded-sm border p-3.5 ${
                              isActive
                                ? 'border-accent bg-accent-wash/40'
                                : 'border-line bg-surface-sunken'
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <label className="flex items-center gap-2 text-sm font-medium text-ink">
                                <input
                                  type="radio"
                                  name="active-scoring-profile"
                                  checked={isActive}
                                  onChange={() =>
                                    setScoring((prev) => ({
                                      ...prev,
                                      active_profile: prof.name,
                                    }))
                                  }
                                />
                                <span>{prof.name}</span>
                              </label>
                              {isActive ? (
                                <span className="text-xs font-medium text-accent">当前生效</span>
                              ) : null}
                            </div>

                            <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                              {(['w1', 'w2', 'w3', 'w4'] as const).map((wKey) => (
                                <label key={wKey} className="block text-xs text-ink-muted">
                                  {wKey === 'w1'
                                    ? 'w1（频次）'
                                    : wKey === 'w2'
                                      ? 'w2（失败率）'
                                      : wKey === 'w3'
                                        ? 'w3（业务价值）'
                                        : 'w4（不满）'}
                                  <input
                                    type="number"
                                    min={0}
                                    max={2}
                                    step={0.1}
                                    value={prof[wKey]}
                                    onChange={(e) => {
                                      const parsed = Number.parseFloat(e.target.value);
                                      const clamped = Number.isFinite(parsed)
                                        ? Math.max(0, Math.min(2, Number(parsed.toFixed(1))))
                                        : 1.0;
                                      setScoring((prev) => ({
                                        ...prev,
                                        profiles: prev.profiles.map((p, i) =>
                                          i === idx ? { ...p, [wKey]: clamped } : p,
                                        ),
                                      }));
                                    }}
                                    className="mt-1 h-8 w-full rounded-sm border border-line-strong bg-surface px-2 font-mono text-xs text-ink tabular-nums"
                                  />
                                </label>
                              ))}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  <div className="border-t border-line pt-5">
                    <div className="mb-2 text-xs font-medium text-ink">
                      二级大类业务价值权重（1.0–5.0）
                    </div>
                    <div className="divide-y divide-line rounded-sm border border-line bg-surface">
                      {Object.entries(scoring.category_value_weights).map(([catName, val]) => (
                        <div
                          key={catName}
                          className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5"
                        >
                          <span className="text-sm text-ink">{catName}</span>
                          <div className="flex items-center gap-2">
                            <input
                              type="number"
                              min={1}
                              max={5}
                              step={0.5}
                              value={val}
                              onChange={(e) => {
                                const parsed = Number.parseFloat(e.target.value);
                                const clamped = Number.isFinite(parsed)
                                  ? Math.max(1, Math.min(5, parsed))
                                  : 3.0;
                                setScoring((prev) => ({
                                  ...prev,
                                  category_value_weights: {
                                    ...prev.category_value_weights,
                                    [catName]: clamped,
                                  },
                                }));
                              }}
                              className="h-8 w-24 rounded-sm border border-line-strong bg-surface px-2 font-mono text-xs text-ink tabular-nums"
                            />
                            <button
                              type="button"
                              onClick={() =>
                                setScoring((prev) => {
                                  const nextMap = { ...prev.category_value_weights };
                                  delete nextMap[catName];
                                  return { ...prev, category_value_weights: nextMap };
                                })
                              }
                              title="删除大类权重"
                              className="inline-flex h-8 w-8 items-center justify-center rounded-sm text-ink-muted hover:bg-surface-hover hover:text-danger"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        value={newCategoryName}
                        onChange={(e) => setNewCategoryName(e.target.value)}
                        placeholder="新增二级大类名称（例如：退款纠纷）"
                        className="h-8 flex-1 min-w-[180px] rounded-sm border border-line-strong bg-surface px-2.5 text-xs text-ink"
                      />
                      <input
                        type="number"
                        min={1}
                        max={5}
                        step={0.5}
                        value={newCategoryWeight}
                        onChange={(e) => setNewCategoryWeight(e.target.value)}
                        className="h-8 w-24 rounded-sm border border-line-strong bg-surface px-2 font-mono text-xs text-ink tabular-nums"
                      />
                      <button
                        type="button"
                        onClick={() => {
                          const name = newCategoryName.trim();
                          if (!name) return;
                          const w = Math.max(
                            1,
                            Math.min(5, Number.parseFloat(newCategoryWeight) || 3.0),
                          );
                          setScoring((prev) => ({
                            ...prev,
                            category_value_weights: {
                              ...prev.category_value_weights,
                              [name]: w,
                            },
                          }));
                          setNewCategoryName('');
                          setNewCategoryWeight('3.0');
                        }}
                        className="inline-flex h-8 items-center rounded-sm border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-hover"
                      >
                        添加大类权重
                      </button>
                    </div>
                  </div>

                  <div className="pt-2">
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() =>
                        void persistFullSettings(
                          { scoring },
                          '默认权重与大类业务价值配置已保存，新任务及机会排序页将应用此口径。',
                        )
                      }
                      className="inline-flex h-9 items-center rounded-sm bg-accent px-4 text-sm font-medium text-ink-inverse transition-colors duration-fast hover:bg-accent-hover disabled:opacity-50"
                    >
                      {saving ? '保存中...' : '保存默认权重配置'}
                    </button>
                  </div>
                </div>
              )}
            </section>
          ) : (
            <EmptyBlock
              title={`${SECTIONS.find((s) => s.key === section)?.label ?? '该配置'}暂未启用`}
              description="请选择左侧导航中的其他设置分组。"
            />
          )}
        </div>
      </div>
    </div>
  );
}
