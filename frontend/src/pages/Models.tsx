import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle,
  ChevronDown,
  ChevronRight,
  Cloud,
  Cpu,
  Key,
  Monitor,
  RefreshCw,
  Settings,
  Sparkles,
  Wifi,
  WifiOff,
  XCircle,
  Zap,
} from 'lucide-react';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

interface ModelItem {
  id: string;
  name: string;
  desc: string;
  size_gb?: number;
}

interface ProviderGroup {
  provider: string;
  label: string;
  type: 'cloud' | 'local';
  models: ModelItem[];
}

interface TestResult {
  ok: boolean;
  latency_ms: number;
  message: string;
}

const providerDecor: Record<string, { icon: string; accent: string; chip: string }> = {
  openai: { icon: '◎', accent: 'bg-[#0f8a72]/12 text-[#0f8a72]', chip: 'bg-[#0f8a72]/10 text-[#0f8a72]' },
  anthropic: { icon: '◌', accent: 'bg-[#ef7e56]/12 text-[#b55230]', chip: 'bg-[#ef7e56]/10 text-[#b55230]' },
  zhipu: { icon: '◈', accent: 'bg-[#5b7ae5]/12 text-[#4760b9]', chip: 'bg-[#5b7ae5]/12 text-[#4760b9]' },
  ollama: { icon: '◍', accent: 'bg-[#c9a227]/14 text-[#866d1c]', chip: 'bg-[#c9a227]/14 text-[#866d1c]' },
  modelscope: { icon: '◔', accent: 'bg-[#137a99]/12 text-[#137a99]', chip: 'bg-[#137a99]/12 text-[#137a99]' },
  openai_compatible: { icon: '◇', accent: 'bg-[#1e2b27]/8 text-[#1e2b27]', chip: 'bg-[#1e2b27]/8 text-[#1e2b27]' },
  ollama_glmocr: { icon: '◐', accent: 'bg-[#7a5de8]/12 text-[#6248bf]', chip: 'bg-[#7a5de8]/12 text-[#6248bf]' },
};

function TestBadge({ result }: { result: TestResult | null | 'loading' }) {
  if (!result) return null;
  if (result === 'loading') {
    return (
      <span className="app-chip bg-[#c9a227]/14 text-[#866d1c]">
        <RefreshCw className="h-3.5 w-3.5 animate-spin" />
        测试中
      </span>
    );
  }
  return result.ok ? (
    <span className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">
      <Wifi className="h-3.5 w-3.5" />
      {result.latency_ms}ms
    </span>
  ) : (
    <span className="app-chip bg-[#ef7e56]/10 text-[#b55230]">
      <WifiOff className="h-3.5 w-3.5" />
      失败
    </span>
  );
}

function ProviderCard({
  group,
  currentLLM,
  currentVision,
  isVisionSection,
  onSwitchLLM,
  onSwitchVision,
  onTest,
  testResults,
  apiKeys,
  baseUrls,
  onApiKeyChange,
  onBaseUrlChange,
  onSaveApiKey,
}: {
  group: ProviderGroup;
  currentLLM: { provider: string; model: string };
  currentVision: { provider: string; model: string };
  isVisionSection: boolean;
  onSwitchLLM: (provider: string, model: string) => void;
  onSwitchVision: (provider: string, model: string) => void;
  onTest: (provider: string, model: string) => void;
  testResults: Record<string, TestResult | 'loading'>;
  apiKeys: Record<string, string>;
  baseUrls: Record<string, string>;
  onApiKeyChange: (provider: string, val: string) => void;
  onBaseUrlChange: (provider: string, val: string) => void;
  onSaveApiKey: (provider: string) => void;
}) {
  const [expanded, setExpanded] = useState(true);
  const [showKey, setShowKey] = useState(false);

  const decor = providerDecor[group.provider] || providerDecor.openai_compatible;
  const needsApiKey = group.type === 'cloud' || group.provider === 'openai_compatible';
  const showBaseUrlInput = ['openai', 'ollama', 'modelscope', 'openai_compatible'].includes(group.provider);

  const apiKeyPlaceholder: Record<string, string> = {
    openai: 'sk-xxxxxxxxxxxxxxxxxxxxxxxx',
    anthropic: 'sk-ant-xxxxxxxxxxxxxxxxxxxxxxxx',
    zhipu: 'xxxxxxxxxxxxxxxxxxxxxxxx.xxxxxxxxx',
    modelscope: 'ms-xxxxxxxxxxxxxxxxxxxxxxxx',
    openai_compatible: 'optional-api-key',
  };
  const baseUrlPlaceholder: Record<string, string> = {
    openai: 'https://api.openai.com/v1',
    ollama: 'http://127.0.0.1:11434',
    modelscope: 'https://api-inference.modelscope.cn/v1',
    openai_compatible: 'http://127.0.0.1:1234/v1',
  };

  return (
    <article className="section-card overflow-hidden">
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex w-full items-center justify-between border-b border-[#22342d]/8 px-5 py-4 text-left"
      >
        <div className="flex items-center gap-4">
          <div className={`flex h-12 w-12 items-center justify-center rounded-[1.3rem] text-xl font-semibold ${decor.accent}`}>
            {decor.icon}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <div className="text-lg font-semibold text-[#1e2b27]">{group.label}</div>
              <span className={`app-chip ${decor.chip}`}>{group.type === 'local' ? '本地' : '云端'}</span>
            </div>
            <div className="mt-1 text-sm text-[#62716c]">{group.models.length} 个可选模型</div>
          </div>
        </div>
        {expanded ? <ChevronDown className="h-4 w-4 text-[#7a8983]" /> : <ChevronRight className="h-4 w-4 text-[#7a8983]" />}
      </button>

      {expanded && (
        <div className="bg-white/70">
          {needsApiKey && (
            <div className="flex items-center gap-3 border-b border-[#22342d]/6 bg-[#f7f2ea] px-5 py-3">
              <Key className="h-4 w-4 shrink-0 text-[#7a8983]" />
              <input
                type={showKey ? 'text' : 'password'}
                placeholder={`${group.label} API Key：${apiKeyPlaceholder[group.provider] || ''}`}
                value={apiKeys[group.provider] || ''}
                onChange={(e) => onApiKeyChange(group.provider, e.target.value)}
                className="min-w-0 flex-1 bg-transparent text-sm text-[#1e2b27] outline-none placeholder:text-[#7a8983]"
              />
              <button
                onClick={() => setShowKey(!showKey)}
                className="text-xs text-[#7a8983] transition hover:text-[#1e2b27]"
              >
                {showKey ? '隐藏' : '显示'}
              </button>
              <button onClick={() => onSaveApiKey(group.provider)} className="app-button app-button-primary !px-3 !py-2 text-xs">
                保存
              </button>
            </div>
          )}

          {showBaseUrlInput && (
            <div className="flex items-center gap-3 border-b border-[#22342d]/6 bg-[#f7f2ea] px-5 py-3">
              <Settings className="h-4 w-4 shrink-0 text-[#7a8983]" />
              <input
                type="text"
                placeholder={`Base URL：${baseUrlPlaceholder[group.provider] || ''}`}
                value={baseUrls[group.provider] || ''}
                onChange={(e) => onBaseUrlChange(group.provider, e.target.value)}
                className="min-w-0 flex-1 bg-transparent text-sm text-[#1e2b27] outline-none placeholder:text-[#7a8983]"
              />
            </div>
          )}

          {group.models.length === 0 ? (
            <div className="px-5 py-8 text-center">
              <Monitor className="mx-auto h-10 w-10 text-[#c3baae]" />
              <div className="mt-4 text-lg font-semibold text-[#1e2b27]">暂无可用模型</div>
              <div className="mt-2 text-sm leading-7 text-[#62716c]">
                {group.provider === 'ollama' ? '请确认 Ollama 正在运行并已安装模型。' : '当前 provider 尚未返回候选模型列表。'}
              </div>
            </div>
          ) : (
            <div className="divide-y divide-[#22342d]/6">
              {group.models.map((model) => {
                const isActiveLLM = !isVisionSection && currentLLM.provider === group.provider && currentLLM.model === model.id;
                const isActiveVision = isVisionSection && currentVision.provider === group.provider && currentVision.model === model.id;
                const isActive = isActiveLLM || isActiveVision;
                const testKey = `${group.provider}:${model.id}`;

                return (
                  <div
                    key={model.id}
                    className={`flex flex-col gap-4 px-5 py-4 md:flex-row md:items-center md:justify-between ${
                      isActive ? 'bg-[#edf8f5]' : 'bg-transparent'
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[#1e2b27]">{model.name}</span>
                        {typeof model.size_gb === 'number' && (
                          <span className="app-chip bg-[#1e2b27]/8 text-[#1e2b27]">{model.size_gb} GB</span>
                        )}
                        {isActive && <span className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">使用中</span>}
                      </div>
                      <div className="mt-1 text-sm leading-6 text-[#61716c]">{model.desc}</div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 md:justify-end">
                      <TestBadge result={testResults[testKey] || null} />
                      <button
                        onClick={() => onTest(group.provider, model.id)}
                        className="app-button app-button-secondary !px-3 !py-2 text-xs"
                        title="测试连接"
                      >
                        <Zap className="h-3.5 w-3.5" />
                        测试
                      </button>
                      {!isActive ? (
                        <button
                          onClick={() => (isVisionSection ? onSwitchVision(group.provider, model.id) : onSwitchLLM(group.provider, model.id))}
                          className="app-button app-button-primary !px-3 !py-2 text-xs"
                        >
                          切换
                        </button>
                      ) : (
                        <span className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">已选中</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export default function Models() {
  const queryClient = useQueryClient();
  const [apiKeys, setApiKeys] = useState<Record<string, string>>({});
  const [baseUrls, setBaseUrls] = useState<Record<string, string>>({});
  const [testResults, setTestResults] = useState<Record<string, TestResult | 'loading'>>({});
  const [activeTab, setActiveTab] = useState<'llm' | 'vision'>('llm');
  const [switchMsg, setSwitchMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const { data: currentData } = useQuery({
    queryKey: ['model-current'],
    queryFn: async () => {
      const { data } = await axios.get(`${API_BASE}/api/v1/models/current`);
      return data.config;
    },
    refetchInterval: 10000,
  });

  const { data: presetsData, isLoading: presetsLoading, refetch: refetchPresets } = useQuery({
    queryKey: ['model-presets'],
    queryFn: async () => {
      const { data } = await axios.get(`${API_BASE}/api/v1/models/presets`);
      return data.presets;
    },
  });

  useEffect(() => {
    if (!currentData) return;
    setBaseUrls({
      openai: currentData.openai_base_url || '',
      ollama: currentData.ollama_base_url || '',
      modelscope: currentData.modelscope_base_url || '',
      openai_compatible: currentData.openai_compatible_base_url || '',
    });
  }, [currentData]);

  const switchLLMMutation = useMutation({
    mutationFn: async ({ provider, model }: { provider: string; model: string }) => {
      const { data } = await axios.post(`${API_BASE}/api/v1/models/switch/llm`, {
        provider,
        model,
        api_key: apiKeys[provider] || '',
        base_url: baseUrls[provider] || '',
      });
      return data;
    },
    onSuccess: (data) => {
      setSwitchMsg({ ok: true, text: data.message });
      queryClient.invalidateQueries({ queryKey: ['model-current'] });
      setTimeout(() => setSwitchMsg(null), 3000);
    },
    onError: (err: any) => {
      setSwitchMsg({ ok: false, text: err?.response?.data?.detail || '切换失败' });
      setTimeout(() => setSwitchMsg(null), 4000);
    },
  });

  const switchVisionMutation = useMutation({
    mutationFn: async ({ provider, model }: { provider: string; model: string }) => {
      const { data } = await axios.post(`${API_BASE}/api/v1/models/switch/vision`, { provider, model });
      return data;
    },
    onSuccess: (data) => {
      setSwitchMsg({ ok: true, text: data.message });
      queryClient.invalidateQueries({ queryKey: ['model-current'] });
      setTimeout(() => setSwitchMsg(null), 3000);
    },
    onError: (err: any) => {
      setSwitchMsg({ ok: false, text: err?.response?.data?.detail || '切换失败' });
      setTimeout(() => setSwitchMsg(null), 4000);
    },
  });

  const saveKeyMutation = useMutation({
    mutationFn: async ({ provider, api_key }: { provider: string; api_key: string }) => {
      const { data } = await axios.post(`${API_BASE}/api/v1/models/apikey`, { provider, api_key });
      return data;
    },
    onSuccess: () => {
      setSwitchMsg({ ok: true, text: 'API Key 已保存' });
      setTimeout(() => setSwitchMsg(null), 2000);
    },
  });

  const handleTest = async (provider: string, model: string) => {
    const key = `${provider}:${model}`;
    setTestResults((prev) => ({ ...prev, [key]: 'loading' }));
    try {
      const { data } = await axios.post(`${API_BASE}/api/v1/models/test`, {
        provider,
        model,
        api_key: apiKeys[provider] || '',
        base_url: baseUrls[provider] || '',
      });
      setTestResults((prev) => ({ ...prev, [key]: data }));
    } catch {
      setTestResults((prev) => ({ ...prev, [key]: { ok: false, latency_ms: 0, message: '请求异常' } }));
    }
  };

  const currentLLM = {
    provider: currentData?.llm_provider || '',
    model: currentData?.llm_model || '',
  };
  const currentVision = {
    provider: currentData?.vision_model_provider || '',
    model: currentData?.vision_model || '',
  };

  const visionGroups: ProviderGroup[] = presetsData?.vision?.groups || [];
  const localRuntimes = presetsData?.local_runtimes || [];
  const llmProviders = ['openai', 'anthropic', 'zhipu', 'modelscope', 'ollama', 'openai_compatible'];
  const llmGroups: ProviderGroup[] = llmProviders.map((provider) => presetsData?.[provider]).filter(Boolean) as ProviderGroup[];
  const isSwitching = switchLLMMutation.isPending || switchVisionMutation.isPending;

  return (
    <div className="section-grid max-w-6xl">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.08fr_0.92fr]">
          <div className="space-y-5">
            <div className="eyebrow">
              <Settings className="h-3.5 w-3.5" />
              Model Atrium
            </div>
            <div>
              <h1 className="display-title text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                在同一页里调度主模型、视觉模型和本地运行时，不必重启服务。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#566660]">
                模型中枢现在和其他页面使用同一套控制台语言。这里负责读取后端配置、动态模型列表和本地运行时扫描结果，并直接触发热切换。
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="metric-tile">
                <div className="metric-kicker">Panels</div>
                <div className="mt-2 display-title text-4xl font-semibold text-[#1e2b27]">2</div>
                <div className="mt-1 text-sm text-[#5f6f69]">主 LLM / 视觉模型</div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Local Runtimes</div>
                <div className="mt-2 display-title text-4xl font-semibold text-[#1e2b27]">{localRuntimes.length}</div>
                <div className="mt-1 text-sm text-[#5f6f69]">可自动扫描端点</div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Catalog</div>
                <div className="mt-2 display-title text-4xl font-semibold text-[#1e2b27]">{llmGroups.length + visionGroups.length}</div>
                <div className="mt-1 text-sm text-[#5f6f69]">provider 分组</div>
              </div>
            </div>
          </div>

          <div className="section-card p-5 md:p-6">
            <div className="flex items-center justify-between gap-4">
              <div>
                <div className="metric-kicker">Current Routing</div>
                <div className="mt-2 display-title text-3xl font-semibold text-[#1e2b27]">
                  {activeTab === 'llm' ? '主模型面板' : '视觉模型面板'}
                </div>
              </div>
              <button onClick={() => refetchPresets()} className="app-button app-button-secondary">
                <RefreshCw className="h-4 w-4" />
                刷新列表
              </button>
            </div>

            {currentData && (
              <div className="mt-6 grid gap-3 sm:grid-cols-2">
                <div className="metric-tile">
                  <div className="metric-kicker">Current LLM</div>
                  <div className="mt-2 text-lg font-semibold text-[#1e2b27]">{currentData.llm_model || '-'}</div>
                  <div className="mt-1 flex items-center gap-2 text-sm text-[#5f6f69]">
                    <Cpu className="h-4 w-4" />
                    {currentData.llm_provider}
                  </div>
                </div>
                <div className="metric-tile">
                  <div className="metric-kicker">Current Vision</div>
                  <div className="mt-2 text-lg font-semibold text-[#1e2b27]">{currentData.vision_model || '-'}</div>
                  <div className="mt-1 flex items-center gap-2 text-sm text-[#5f6f69]">
                    <Cloud className="h-4 w-4" />
                    {currentData.vision_model_provider}
                  </div>
                </div>
              </div>
            )}

            <div className="mt-6 section-card-muted p-4">
              <div className="flex items-start gap-3">
                <Sparkles className="mt-0.5 h-4 w-4 text-[#0f8a72]" />
                <div className="text-sm leading-7 text-[#586862]">
                  所有切换动作都会通过后端接口持久化到 `.env` 并刷新运行态配置，不改动前端本地存储。
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {switchMsg && (
        <div className={`section-card flex items-center gap-3 px-4 py-3 text-sm font-medium ${switchMsg.ok ? 'bg-[#edf8f5] text-[#0f8a72]' : 'bg-[#fff2ee] text-[#b55230]'}`}>
          {switchMsg.ok ? <CheckCircle className="h-4 w-4 shrink-0" /> : <XCircle className="h-4 w-4 shrink-0" />}
          {switchMsg.text}
        </div>
      )}

      <div className="section-card-muted flex w-fit gap-1 p-1.5">
        <button
          onClick={() => setActiveTab('llm')}
          className={`rounded-full px-5 py-2 text-sm font-medium transition-colors ${
            activeTab === 'llm' ? 'bg-white text-[#1e2b27] shadow-[0_10px_24px_rgba(30,43,39,0.08)]' : 'text-[#667670] hover:text-[#1e2b27]'
          }`}
        >
          主 LLM 模型
        </button>
        <button
          onClick={() => setActiveTab('vision')}
          className={`rounded-full px-5 py-2 text-sm font-medium transition-colors ${
            activeTab === 'vision' ? 'bg-white text-[#1e2b27] shadow-[0_10px_24px_rgba(30,43,39,0.08)]' : 'text-[#667670] hover:text-[#1e2b27]'
          }`}
        >
          视觉模型
        </button>
      </div>

      {presetsLoading ? (
        <div className="grid gap-4">
          {[1, 2, 3].map((index) => (
            <div key={index} className="section-card animate-pulse p-6">
              <div className="mb-3 h-5 w-1/4 rounded bg-[#ddd6ca]" />
              <div className="h-4 w-1/2 rounded bg-[#ece4d9]" />
            </div>
          ))}
        </div>
      ) : activeTab === 'llm' ? (
        <div className="section-grid">
          {localRuntimes.length > 0 && (
            <section className="section-card p-5 md:p-6">
              <div className="eyebrow">Runtime Scan</div>
              <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">本地运行时</h2>
              <div className="mt-6 grid gap-3">
                {localRuntimes.map((runtime: any) => (
                  <div key={`${runtime.runtime}:${runtime.base_url}`} className="section-card-muted flex flex-col gap-4 p-4 md:flex-row md:items-center md:justify-between">
                    <div>
                      <div className="font-semibold text-[#1e2b27]">{runtime.label}</div>
                      <div className="mt-1 text-sm text-[#5f6f69]">{runtime.base_url}</div>
                      <div className="mt-2 text-xs text-[#778681]">
                        {(runtime.models || []).map((model: any) => model.id).slice(0, 4).join(', ')}
                      </div>
                    </div>
                    <button
                      onClick={() => setBaseUrls((prev) => ({ ...prev, [runtime.provider]: runtime.base_url }))}
                      className="app-button app-button-secondary !px-3 !py-2 text-xs"
                    >
                      填入端点
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="grid gap-4">
            {llmGroups.map((group) => (
              <ProviderCard
                key={group.provider}
                group={group}
                currentLLM={currentLLM}
                currentVision={currentVision}
                isVisionSection={false}
                onSwitchLLM={(provider, model) => switchLLMMutation.mutate({ provider, model })}
                onSwitchVision={(provider, model) => switchVisionMutation.mutate({ provider, model })}
                onTest={handleTest}
                testResults={testResults}
                apiKeys={apiKeys}
                baseUrls={baseUrls}
                onApiKeyChange={(provider, value) => setApiKeys((prev) => ({ ...prev, [provider]: value }))}
                onBaseUrlChange={(provider, value) => setBaseUrls((prev) => ({ ...prev, [provider]: value }))}
                onSaveApiKey={(provider) => saveKeyMutation.mutate({ provider, api_key: apiKeys[provider] || '' })}
              />
            ))}
          </section>
        </div>
      ) : (
        <div className="section-grid">
          <div className="section-card flex items-start gap-3 px-4 py-3 text-sm text-[#866d1c]">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>视觉模型用于图表分析（TEM/SEM/动力学曲线等）。本地 GLM-OCR 需 Ollama ≥ v0.18.0。</span>
          </div>
          <section className="grid gap-4">
            {visionGroups.map((group) => (
              <ProviderCard
                key={group.provider}
                group={group}
                currentLLM={currentLLM}
                currentVision={currentVision}
                isVisionSection={true}
                onSwitchLLM={(provider, model) => switchLLMMutation.mutate({ provider, model })}
                onSwitchVision={(provider, model) => switchVisionMutation.mutate({ provider, model })}
                onTest={handleTest}
                testResults={testResults}
                apiKeys={apiKeys}
                baseUrls={baseUrls}
                onApiKeyChange={(provider, value) => setApiKeys((prev) => ({ ...prev, [provider]: value }))}
                onBaseUrlChange={(provider, value) => setBaseUrls((prev) => ({ ...prev, [provider]: value }))}
                onSaveApiKey={(provider) => saveKeyMutation.mutate({ provider, api_key: apiKeys[provider] || '' })}
              />
            ))}
          </section>
        </div>
      )}

      {isSwitching && (
        <div className="fixed bottom-6 right-6 flex items-center gap-3 rounded-[1.25rem] bg-[#1e2b27] px-5 py-3 text-sm text-white shadow-xl">
          <RefreshCw className="h-4 w-4 animate-spin" />
          正在切换模型，无需重启服务...
        </div>
      )}
    </div>
  );
}
