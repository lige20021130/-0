import type { ReactNode } from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  Activity,
  ArrowUpRight,
  BrainCircuit,
  ClipboardList,
  Cpu,
  Database,
  Home,
  Orbit,
  Upload,
} from 'lucide-react';

const navItems = [
  { path: '/', label: '总览', hint: '系统状态与指标', icon: Home },
  { path: '/upload', label: '上传文献', hint: '投递 PDF 并发起流程', icon: Upload },
  { path: '/models', label: '模型中枢', hint: '切换 LLM 与视觉模型', icon: BrainCircuit },
  { path: '/skills', label: '技能编组', hint: '查看智能体能力面', icon: Cpu },
  { path: '/data', label: '数据检索', hint: '浏览结构化记录', icon: Database },
  { path: '/reviews', label: '审核队列', hint: '人工复核冲突字段', icon: ClipboardList },
];

const routeCopy: Record<string, { title: string; summary: string }> = {
  '/': { title: 'Nanozyme Console', summary: '把 PDF、模型和证据抽取流程收束到同一张控制台里。' },
  '/upload': { title: 'Ingestion Studio', summary: '上传文献、批量投递，并把任务送进抽取管线。' },
  '/models': { title: 'Model Atrium', summary: '调度主模型、视觉模型与本地运行时。' },
  '/skills': { title: 'Agent Atlas', summary: '查看每个智能体的职责、工具与风险说明。' },
  '/data': { title: 'Evidence Ledger', summary: '检索论文、动力学记录与导出结果。' },
  '/reviews': { title: 'Review Desk', summary: '人工复核冲突与模糊字段，回写最终判定。' },
};

function SectionLabel() {
  const location = useLocation();
  const match = routeCopy[location.pathname] || {
    title: 'Nanozyme Console',
    summary: '系统界面已准备好继续探索。',
  };

  return (
    <div className="section-card-muted px-4 py-3">
      <div className="flex items-center gap-3">
        <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[#0f8a72]/12 text-[#0f8a72]">
          <Orbit className="h-5 w-5" />
        </div>
        <div>
          <div className="display-title text-xl font-semibold text-[#1e2b27]">{match.title}</div>
          <div className="text-sm text-[#51625c]">{match.summary}</div>
        </div>
      </div>
    </div>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const location = useLocation();

  return (
    <div className="app-shell">
      <div className="relative z-10 mx-auto flex min-h-screen max-w-[1600px] flex-col gap-6 px-4 py-4 lg:flex-row lg:px-6 lg:py-6">
        <aside className="glass-panel w-full rounded-[2rem] p-4 lg:sticky lg:top-6 lg:h-[calc(100vh-3rem)] lg:w-[300px] lg:self-start lg:p-5">
          <div className="flex items-start justify-between gap-4 border-b border-[#22342d]/10 pb-5">
            <div className="space-y-3">
              <div className="eyebrow">
                <Activity className="h-3.5 w-3.5" />
                Nanozyme Agent
              </div>
              <div>
                <div className="display-title text-3xl font-semibold text-[#1e2b27]">Research Ops</div>
                <p className="mt-2 max-w-[18rem] text-sm leading-6 text-[#4d5d57]">
                  面向纳米酶文献抽取的实验控制台，聚合上传、模型切换、进度追踪和人工复核。
                </p>
              </div>
            </div>
            <div className="rounded-2xl border border-[#22342d]/10 bg-white/70 p-3 text-[#ef7e56]">
              <Orbit className="h-6 w-6" />
            </div>
          </div>

          <nav className="mt-5 grid gap-2">
            {navItems.map((item) => {
              const active = location.pathname === item.path;
              return (
                <Link
                  key={item.path}
                  to={item.path}
                  className={`group rounded-[1.4rem] border px-4 py-3 transition-all ${
                    active
                      ? 'border-[#0f8a72]/25 bg-[#0f8a72]/10 shadow-[0_14px_30px_rgba(15,138,114,0.14)]'
                      : 'border-transparent bg-white/50 hover:border-[#22342d]/10 hover:bg-white/80'
                  }`}
                >
                  <div className="flex items-start gap-3">
                    <div
                      className={`mt-0.5 flex h-10 w-10 items-center justify-center rounded-2xl ${
                        active ? 'bg-[#0f8a72] text-white' : 'bg-[#f3ede2] text-[#1e2b27]'
                      }`}
                    >
                      <item.icon className="h-4.5 w-4.5" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-3">
                        <span className="font-semibold text-[#1e2b27]">{item.label}</span>
                        <ArrowUpRight
                          className={`h-4 w-4 transition-transform ${
                            active ? 'text-[#0f8a72]' : 'text-[#7a8983] group-hover:translate-x-0.5 group-hover:-translate-y-0.5'
                          }`}
                        />
                      </div>
                      <div className="mt-1 text-sm text-[#5d6c66]">{item.hint}</div>
                    </div>
                  </div>
                </Link>
              );
            })}
          </nav>

          <div className="mt-5 section-card p-4">
            <div className="text-xs font-semibold uppercase tracking-[0.18em] text-[#0f8a72]">Pipeline Note</div>
            <div className="mt-3 display-title text-xl font-semibold text-[#1e2b27]">Single Route, Multiple Signals</div>
            <p className="mt-2 text-sm leading-6 text-[#55645f]">
              当前系统对外只暴露一条抽取主路径，但内部会整合解析器富化、evidence-first 抽取和 review 回写。
            </p>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col gap-6">
          <header className="glass-panel flex flex-col gap-4 rounded-[2rem] p-4 md:flex-row md:items-center md:justify-between md:p-5">
            <SectionLabel />
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="metric-tile min-w-[150px]">
                <div className="metric-kicker">Mode</div>
                <div className="mt-2 text-lg font-semibold text-[#1e2b27]">Evidence-first</div>
                <div className="mt-1 text-sm text-[#5c6b66]">在线编排</div>
              </div>
              <div className="metric-tile min-w-[150px]">
                <div className="metric-kicker">Transport</div>
                <div className="mt-2 text-lg font-semibold text-[#1e2b27]">REST + WS</div>
                <div className="mt-1 text-sm text-[#5c6b66]">实时状态同步</div>
              </div>
              <div className="metric-tile min-w-[150px]">
                <div className="metric-kicker">Storage</div>
                <div className="mt-2 text-lg font-semibold text-[#1e2b27]">SQLite Canonical</div>
                <div className="mt-1 text-sm text-[#5c6b66]">兼容 legacy 导出</div>
              </div>
            </div>
          </header>

          <main className="relative z-10 pb-8">{children}</main>
        </div>
      </div>
    </div>
  );
}
