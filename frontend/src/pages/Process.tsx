import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  Activity,
  AlertCircle,
  CheckCircle,
  Clock,
  Database,
  Eye,
  FileText,
  RadioTower,
} from 'lucide-react';

const agentMeta: Record<string, { label: string; icon: JSX.Element; accent: string }> = {
  ingestion: {
    label: '文档预处理',
    icon: <FileText className="h-5 w-5" />,
    accent: 'bg-[#0f8a72]/10 text-[#0f8a72]',
  },
  text_mining: {
    label: '证据抽取',
    icon: <Activity className="h-5 w-5" />,
    accent: 'bg-[#c9a227]/14 text-[#866d1c]',
  },
  vision_analyst: {
    label: '图像分析',
    icon: <Eye className="h-5 w-5" />,
    accent: 'bg-[#ef7e56]/12 text-[#b55230]',
  },
  validator_fusion: {
    label: '校验融合',
    icon: <RadioTower className="h-5 w-5" />,
    accent: 'bg-[#5b7ae5]/12 text-[#4760b9]',
  },
  database: {
    label: '数据落库',
    icon: <Database className="h-5 w-5" />,
    accent: 'bg-[#1e2b27]/8 text-[#1e2b27]',
  },
};

const orderedAgents = ['ingestion', 'text_mining', 'vision_analyst', 'validator_fusion', 'database'];

export default function Process() {
  const { pipelineId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [pipelineState, setPipelineState] = useState<any>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const locationWsUrl = (location.state as { wsUrl?: string } | null)?.wsUrl;
  const storageWsUrl = pipelineId ? sessionStorage.getItem(`nanozyme-ws-url:${pipelineId}`) : null;
  const wsUrl = locationWsUrl || storageWsUrl || null;

  useEffect(() => {
    if (!pipelineId) return;

    const fallbackWsUrl = `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}/ws/pipeline/${pipelineId}`;
    const ws = new WebSocket(wsUrl || fallbackWsUrl);

    ws.onopen = () => setWsConnected(true);
    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.type === 'pipeline_update' && data.pipeline_id === pipelineId) {
        setPipelineState(data.data);
      }
    };
    ws.onerror = () => setWsConnected(false);
    ws.onclose = () => setWsConnected(false);

    return () => ws.close();
  }, [pipelineId, wsUrl]);

  const agents = pipelineState?.agents || {};
  const completedCount = orderedAgents.filter((id) => agents[id]?.status === 'done').length;
  const percent = Math.round((completedCount / orderedAgents.length) * 100);
  const overallFailed = pipelineState?.overall_status === 'error';

  const activeAgentId = useMemo(
    () => orderedAgents.find((id) => agents[id]?.status === 'running') || orderedAgents.find((id) => agents[id]?.status === 'error'),
    [agents],
  );

  const statusBadge = wsConnected
    ? 'bg-[#0f8a72]/10 text-[#0f8a72]'
    : 'bg-[#ef7e56]/12 text-[#b55230]';

  const statusText = wsConnected ? '实时连接' : '连接断开';

  const renderStatusIcon = (status: string) => {
    switch (status) {
      case 'done':
        return <CheckCircle className="h-5 w-5 text-[#0f8a72]" />;
      case 'running':
        return <Clock className="h-5 w-5 animate-pulse text-[#c9a227]" />;
      case 'error':
        return <AlertCircle className="h-5 w-5 text-[#ef7e56]" />;
      default:
        return <Clock className="h-5 w-5 text-[#92a09a]" />;
    }
  };

  if (!pipelineState) {
    return (
      <div className="section-grid">
        <section className="page-hero p-6 md:p-8">
          <div className="relative z-10 max-w-3xl">
            <div className="eyebrow">Pipeline Monitor</div>
            <h1 className="display-title mt-5 text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
              正在接入实时状态流，等待处理管线回传第一帧快照。
            </h1>
            <p className="mt-4 text-base leading-8 text-[#55655f]">
              如果这里长时间没有更新，优先确认上传接口返回的 `ws_url` 是否可达，以及后端 WebSocket 服务是否已经启动。
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              <span className={`app-chip ${statusBadge}`}>
                <RadioTower className="h-4 w-4" />
                {statusText}
              </span>
              {pipelineId && <span className="app-chip bg-white/75 text-[#1e2b27]">pipeline_id: {pipelineId}</span>}
            </div>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="section-grid">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.15fr_0.85fr]">
          <div className="space-y-5">
            <div className="eyebrow">
              <RadioTower className="h-3.5 w-3.5" />
              Live Pipeline
            </div>
            <div>
              <h1 className="display-title text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                处理进度已经和后台对齐，你可以在这里看到每个阶段的即时状态。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#566660]">
                当前页面优先使用上传接口返回的代理安全 WebSocket 地址，其次才按当前 host 回退，因此部署在代理层后也能保持正确连接。
              </p>
            </div>
            <div className="flex flex-wrap gap-3">
              <span className={`app-chip ${statusBadge}`}>
                <RadioTower className="h-4 w-4" />
                {statusText}
              </span>
              <span className="app-chip bg-white/75 text-[#1e2b27]">
                pipeline_id: {pipelineState.pipeline_id || pipelineId}
              </span>
              {activeAgentId && (
                <span className="app-chip bg-[#c9a227]/14 text-[#866d1c]">
                  当前焦点: {agentMeta[activeAgentId]?.label || activeAgentId}
                </span>
              )}
            </div>
          </div>

          <div className="section-card p-5 md:p-6">
            <div className="metric-kicker">Completion</div>
            <div className="mt-3 display-title text-5xl font-semibold text-[#1e2b27]">{percent}%</div>
            <div className="mt-1 text-sm text-[#5b6b65]">{completedCount} / {orderedAgents.length} 个阶段完成</div>
            <div className="mt-5 h-4 overflow-hidden rounded-full bg-[#e4ddd2]">
              <div
                className={`h-full rounded-full transition-all ${
                  overallFailed ? 'bg-[#ef7e56]' : 'bg-[linear-gradient(90deg,#0f8a72,#c9a227,#ef7e56)]'
                }`}
                style={{ width: `${percent}%` }}
              />
            </div>
            {overallFailed && (
              <div className="mt-5 rounded-[1.4rem] border border-[#ef7e56]/18 bg-[#ef7e56]/10 px-4 py-3 text-sm leading-7 text-[#9e4a2d]">
                流水线执行失败，请查看后端日志、模型配置和当前 PDF 是否可解析。
              </div>
            )}
            {!overallFailed && (
              <div className="mt-5 section-card-muted p-4 text-sm leading-7 text-[#566660]">
                处理页会在首次连接成功后直接接收该 pipeline 的当前快照，因此刷新页面也能恢复状态显示。
              </div>
            )}
          </div>
        </div>
      </section>

      <section className="section-card p-5 md:p-6">
        <div className="flex items-center justify-between gap-4">
          <div>
            <div className="eyebrow">Five-Step Flow</div>
            <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">阶段时间线</h2>
          </div>
          {pipelineState.overall_status === 'done' && (
            <button
              onClick={() => navigate('/data')}
              className="app-button app-button-primary"
            >
              查看提取结果
            </button>
          )}
        </div>

        <div className="mt-6 grid gap-4 lg:grid-cols-5">
          {orderedAgents.map((agentId, index) => {
            const agent = agents[agentId] || {};
            const meta = agentMeta[agentId];
            const status = agent.status || 'pending';
            const progress = Number.isFinite(agent.progress) ? agent.progress : 0;

            return (
              <div key={agentId} className="relative">
                {index < orderedAgents.length - 1 && (
                  <div className="absolute left-[calc(100%-1rem)] top-6 hidden h-px w-8 bg-[#d8d1c5] lg:block" />
                )}
                <div className="section-card-muted h-full p-4">
                  <div className="flex items-start justify-between gap-4">
                    <div className={`flex h-12 w-12 items-center justify-center rounded-2xl ${meta.accent}`}>
                      {meta.icon}
                    </div>
                    {renderStatusIcon(status)}
                  </div>
                  <div className="mt-4 text-lg font-semibold text-[#1e2b27]">{meta.label}</div>
                  <div className="mt-1 text-xs uppercase tracking-[0.12em] text-[#7a8983]">{agentId}</div>
                  <div className="mt-3 text-sm leading-6 text-[#586862]">{agent.message || '等待执行。'}</div>

                  <div className="mt-4 h-2 overflow-hidden rounded-full bg-[#ddd6ca]">
                    <div
                      className={`h-full rounded-full ${
                        status === 'done'
                          ? 'bg-[#0f8a72]'
                          : status === 'error'
                            ? 'bg-[#ef7e56]'
                            : status === 'running'
                              ? 'bg-[#c9a227]'
                              : 'bg-[#cfc7bb]'
                      }`}
                      style={{ width: `${status === 'done' ? 100 : progress}%` }}
                    />
                  </div>

                  <div className="mt-3 flex items-center justify-between text-xs text-[#75847f]">
                    <span>{status}</span>
                    <span>{status === 'done' ? '100' : progress}%</span>
                  </div>

                  {agent.skill_used && (
                    <div className="mt-4 app-chip bg-[#5b7ae5]/12 text-[#4760b9]">技能: {agent.skill_used}</div>
                  )}

                  {agent.started_at && (
                    <div className="mt-4 rounded-2xl bg-white/70 px-3 py-2 text-xs text-[#687873]">
                      <div>开始: {new Date(agent.started_at).toLocaleTimeString()}</div>
                      {agent.finished_at && <div className="mt-1">完成: {new Date(agent.finished_at).toLocaleTimeString()}</div>}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
