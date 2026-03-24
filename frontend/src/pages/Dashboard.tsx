import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Database,
  ShieldCheck,
  Sparkles,
  Upload,
} from 'lucide-react';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

const quickLinks = [
  {
    to: '/upload',
    label: '投递新文献',
    summary: '上传 PDF 并立即进入处理管线。',
    icon: Upload,
    tone: 'from-[#0f8a72] to-[#126b5a]',
  },
  {
    to: '/models',
    label: '检查模型路由',
    summary: '确认主 LLM、视觉模型和本地运行时可用。',
    icon: Cpu,
    tone: 'from-[#ef7e56] to-[#c35d39]',
  },
  {
    to: '/data',
    label: '打开证据账本',
    summary: '浏览结构化论文与动力学记录。',
    icon: Database,
    tone: 'from-[#c9a227] to-[#8c7321]',
  },
];

export default function Dashboard() {
  const { data: stats, isLoading } = useQuery({
    queryKey: ['stats'],
    queryFn: async () => {
      const { data } = await axios.get(`${API_BASE}/api/v1/stats`);
      return data;
    },
  });

  const { data: systemStatus } = useQuery({
    queryKey: ['system-status'],
    queryFn: async () => {
      const { data } = await axios.get(`${API_BASE}/api/v1/system/status`);
      return data;
    },
    refetchInterval: 30000,
  });

  const isHealthy = systemStatus?.status === 'healthy';

  return (
    <div className="section-grid">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.2fr_0.8fr]">
          <div className="max-w-3xl space-y-5">
            <div className="eyebrow">
              <Sparkles className="h-3.5 w-3.5" />
              Nanzyme Literature Extraction Console
            </div>
            <div>
              <h1 className="display-title max-w-3xl text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                把 PDF 解析、证据抽取、模型调度和人工复核收进一个更清晰的研究工作台。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#52625c] md:text-lg">
                当前界面围绕“在线主路径”重构：你可以从上传入口发起任务，在处理页追踪每一步状态，再回到数据检索和审核页完成闭环。
              </p>
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <div className="metric-tile">
                <div className="metric-kicker">Primary Path</div>
                <div className="mt-2 text-xl font-semibold text-[#1e2b27]">Upload → Parse → Verify</div>
                <div className="mt-2 text-sm text-[#5d6c66]">围绕同一条 orchestrator 在线链路展开。</div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Runtime</div>
                <div className="mt-2 text-xl font-semibold text-[#1e2b27]">FastAPI + React</div>
                <div className="mt-2 text-sm text-[#5d6c66]">REST、WebSocket 与前端控制台同步协作。</div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Storage</div>
                <div className="mt-2 text-xl font-semibold text-[#1e2b27]">Canonical + Legacy</div>
                <div className="mt-2 text-sm text-[#5d6c66]">既保留规范化结果，也兼容旧数据视图与导出。</div>
              </div>
            </div>
          </div>

          <div className="section-card flex flex-col justify-between p-5 md:p-6">
            <div className="flex items-center justify-between gap-4">
              <div>
                <div className="metric-kicker">System Health</div>
                <div className="mt-2 display-title text-3xl font-semibold text-[#1e2b27]">
                  {isHealthy ? '稳定运行' : systemStatus?.status === 'degraded' ? '部分降级' : '需要关注'}
                </div>
              </div>
              <div
                className={`flex h-14 w-14 items-center justify-center rounded-3xl ${
                  isHealthy ? 'bg-[#0f8a72]/12 text-[#0f8a72]' : 'bg-[#ef7e56]/12 text-[#ef7e56]'
                }`}
              >
                {isHealthy ? <ShieldCheck className="h-6 w-6" /> : <AlertTriangle className="h-6 w-6" />}
              </div>
            </div>

            <div className="mt-5 rounded-[1.4rem] border border-[#22342d]/8 bg-white/70 p-4">
              <div className="text-sm leading-7 text-[#4f5f59]">
                {systemStatus?.summary || '正在加载系统健康检查结果。'}
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                {(systemStatus?.checks || []).slice(0, 4).map((check: any) => (
                  <span
                    key={check.name}
                    className={`app-chip ${
                      check.status === 'healthy'
                        ? 'bg-[#0f8a72]/10 text-[#0f8a72]'
                        : check.status === 'degraded'
                          ? 'bg-[#c9a227]/14 text-[#866d1c]'
                          : 'bg-[#ef7e56]/12 text-[#b55230]'
                    }`}
                  >
                    {check.label}
                  </span>
                ))}
              </div>
            </div>

            <div className="mt-5 flex items-center justify-between">
              <div className="text-sm text-[#5f6f69]">
                {systemStatus?.issues?.length || 0} 项问题
              </div>
              <Link to="/models" className="app-button app-button-secondary">
                打开模型中枢
                <ArrowRight className="h-4 w-4" />
              </Link>
            </div>
          </div>
        </div>
      </section>

      <section className="grid gap-4 xl:grid-cols-[0.9fr_1.1fr]">
        <div className="section-card p-5 md:p-6">
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="eyebrow">Quick Actions</div>
              <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">下一步该做什么</h2>
            </div>
            {systemStatus && (
              <div
                className={`app-chip ${
                  isHealthy ? 'bg-[#0f8a72]/10 text-[#0f8a72]' : 'bg-[#ef7e56]/12 text-[#b55230]'
                }`}
              >
                {isHealthy ? <CheckCircle2 className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
                {systemStatus.status}
              </div>
            )}
          </div>
          <div className="mt-6 grid gap-4">
            {quickLinks.map((item) => (
              <Link
                key={item.to}
                to={item.to}
                className="group overflow-hidden rounded-[1.6rem] border border-[#22342d]/8 bg-white/70 p-4 transition hover:-translate-y-0.5 hover:shadow-[0_18px_30px_rgba(30,43,39,0.1)]"
              >
                <div className="flex items-start gap-4">
                  <div className={`flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br text-white ${item.tone}`}>
                    <item.icon className="h-5 w-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-4">
                      <div className="text-lg font-semibold text-[#1e2b27]">{item.label}</div>
                      <ArrowRight className="h-4 w-4 text-[#7b8983] transition group-hover:translate-x-0.5" />
                    </div>
                    <div className="mt-1 text-sm leading-6 text-[#5a6963]">{item.summary}</div>
                  </div>
                </div>
              </Link>
            ))}
          </div>
        </div>

        <div className="section-card p-5 md:p-6">
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="eyebrow">Dataset Pulse</div>
              <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">抽取结果概况</h2>
            </div>
            <Link to="/data" className="app-button app-button-secondary">
              查看账本
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>

          {isLoading ? (
            <div className="mt-6 grid gap-4 md:grid-cols-2">
              {[1, 2, 3, 4].map((item) => (
                <div key={item} className="metric-tile animate-pulse">
                  <div className="h-3 w-20 rounded bg-[#d9d2c8]" />
                  <div className="mt-4 h-8 w-24 rounded bg-[#ebe3d7]" />
                  <div className="mt-3 h-4 w-32 rounded bg-[#ebe3d7]" />
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-6 grid gap-4 md:grid-cols-2">
              <div className="metric-tile">
                <div className="metric-kicker">Papers</div>
                <div className="mt-2 flex items-end gap-3">
                  <span className="display-title text-5xl font-semibold text-[#1e2b27]">{stats?.total_papers || 0}</span>
                  <span className="pb-2 text-sm text-[#5c6b66]">文献条目</span>
                </div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Kinetics</div>
                <div className="mt-2 flex items-end gap-3">
                  <span className="display-title text-5xl font-semibold text-[#1e2b27]">{stats?.total_kinetics || 0}</span>
                  <span className="pb-2 text-sm text-[#5c6b66]">动力学记录</span>
                </div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Nanozyme Types</div>
                <div className="mt-2 flex items-end gap-3">
                  <span className="display-title text-5xl font-semibold text-[#1e2b27]">{stats?.by_type?.length || 0}</span>
                  <span className="pb-2 text-sm text-[#5c6b66]">类型面板</span>
                </div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Samples</div>
                <div className="mt-2 flex items-end gap-3">
                  <span className="display-title text-5xl font-semibold text-[#1e2b27]">{stats?.total_nanozymes || 0}</span>
                  <span className="pb-2 text-sm text-[#5c6b66]">纳米酶实体</span>
                </div>
              </div>
            </div>
          )}

          <div className="mt-6 grid gap-4 md:grid-cols-2">
            <div className="section-card-muted p-4">
              <div className="text-sm font-semibold uppercase tracking-[0.14em] text-[#0f8a72]">By Year</div>
              <div className="mt-4 space-y-3">
                {(stats?.by_year || []).slice(0, 5).map((item: any) => (
                  <div key={item.year} className="flex items-center justify-between gap-4">
                    <span className="text-sm text-[#566660]">{item.year}</span>
                    <div className="flex items-center gap-3">
                      <div className="h-2 w-24 overflow-hidden rounded-full bg-[#e4ddd2]">
                        <div
                          className="h-full rounded-full bg-[#0f8a72]"
                          style={{ width: `${Math.min(100, (item.count / Math.max(stats?.total_papers || 1, 1)) * 100)}%` }}
                        />
                      </div>
                      <span className="w-8 text-right text-sm font-semibold text-[#1e2b27]">{item.count}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="section-card-muted p-4">
              <div className="text-sm font-semibold uppercase tracking-[0.14em] text-[#ef7e56]">Top Nanozyme Types</div>
              <div className="mt-4 space-y-3">
                {(stats?.by_type || []).slice(0, 5).map((item: any) => (
                  <div key={item.type} className="flex items-center justify-between gap-4">
                    <span className="max-w-[14rem] truncate text-sm text-[#566660]">{item.type || '未标注'}</span>
                    <span className="app-chip bg-[#ef7e56]/10 text-[#b55230]">{item.count}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {systemStatus && (
        <section className="section-card p-5 md:p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="eyebrow">Health Checks</div>
              <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">运行环境细项</h2>
            </div>
            <div
              className={`app-chip ${
                isHealthy ? 'bg-[#0f8a72]/10 text-[#0f8a72]' : 'bg-[#ef7e56]/12 text-[#b55230]'
              }`}
            >
              {systemStatus.status}
            </div>
          </div>
          <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {(systemStatus.checks || []).map((check: any) => (
              <div key={check.name} className="section-card-muted p-4">
                <div className="flex items-center justify-between gap-4">
                  <div className="font-semibold text-[#1e2b27]">{check.label}</div>
                  <span
                    className={`app-chip ${
                      check.status === 'healthy'
                        ? 'bg-[#0f8a72]/10 text-[#0f8a72]'
                        : check.status === 'degraded'
                          ? 'bg-[#c9a227]/14 text-[#866d1c]'
                          : 'bg-[#ef7e56]/12 text-[#b55230]'
                    }`}
                  >
                    {check.status}
                  </span>
                </div>
                <div className="mt-3 text-sm leading-6 text-[#5b6b65]">{check.reason}</div>
                {check.detail?.path && (
                  <div className="mt-3 rounded-2xl bg-white/70 px-3 py-2 font-mono text-xs text-[#687873]">
                    {check.detail.path}
                  </div>
                )}
                {check.detail?.provider && (
                  <div className="mt-3 text-xs uppercase tracking-[0.14em] text-[#7a8983]">
                    {check.detail.provider} / {check.detail.model}
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
