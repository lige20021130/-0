import { useQuery } from '@tanstack/react-query';
import { AlertCircle, CheckCircle, Cpu, Eye, Wrench } from 'lucide-react';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

export default function Skills() {
  const { data: skillsData, isLoading } = useQuery({
    queryKey: ['skills'],
    queryFn: async () => {
      const { data } = await axios.get(`${API_BASE}/api/v1/skills`);
      return data;
    },
  });

  return (
    <div className="section-grid">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.1fr_0.9fr]">
          <div className="space-y-5">
            <div className="eyebrow">
              <Cpu className="h-3.5 w-3.5" />
              Agent Atlas
            </div>
            <div>
              <h1 className="display-title text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                把 5 个核心智能体的职责、工具面和模型依赖收束成一张能力地图。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#566660]">
                这页主要面向系统维护者：快速判断某个环节靠什么工具运行、是否依赖视觉模型，以及哪些节点最容易引入冲突。
              </p>
            </div>
          </div>

          <div className="section-card p-5 md:p-6">
            <div className="metric-kicker">Coverage</div>
            <div className="mt-3 display-title text-5xl font-semibold text-[#1e2b27]">
              {skillsData?.skills?.length || 0}
            </div>
            <div className="mt-1 text-sm text-[#5d6c66]">已注册的核心能力模块</div>
            <div className="mt-5 section-card-muted p-4 text-sm leading-7 text-[#586862]">
              技能接口仍由后端 `/api/v1/skills` 提供，本页只负责结构化展示，不修改任何后端配置。
            </div>
          </div>
        </div>
      </section>

      {isLoading ? (
        <section className="grid gap-4 lg:grid-cols-2">
          {[1, 2, 3, 4].map((item) => (
            <div key={item} className="section-card p-6">
              <div className="animate-pulse space-y-4">
                <div className="h-5 w-40 rounded bg-[#ddd6ca]" />
                <div className="h-4 w-64 rounded bg-[#ece4d9]" />
                <div className="h-24 rounded bg-[#ece4d9]" />
              </div>
            </div>
          ))}
        </section>
      ) : (
        <section className="grid gap-4 lg:grid-cols-2">
          {skillsData?.skills?.map((skill: any) => (
            <article key={skill.id} className="section-card p-5 md:p-6">
              <div className="flex items-start justify-between gap-4">
                <div className="flex items-start gap-4">
                  <div className="flex h-14 w-14 items-center justify-center rounded-[1.5rem] bg-[#0f8a72]/12 text-[#0f8a72]">
                    <Cpu className="h-6 w-6" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="display-title text-2xl font-semibold text-[#1e2b27]">{skill.name}</h2>
                      {skill.status === 'active' && <CheckCircle className="h-5 w-5 text-[#0f8a72]" />}
                    </div>
                    <p className="mt-2 text-sm leading-7 text-[#5b6b65]">{skill.description}</p>
                  </div>
                </div>
                <span className={`app-chip ${skill.status === 'active' ? 'bg-[#0f8a72]/10 text-[#0f8a72]' : 'bg-[#ef7e56]/10 text-[#b55230]'}`}>
                  {skill.status}
                </span>
              </div>

              <div className="mt-6 grid gap-3 md:grid-cols-3">
                <div className="metric-tile">
                  <div className="metric-kicker">Model</div>
                  <div className="mt-2 break-all text-sm font-semibold text-[#1e2b27]">{skill.model || '未指定'}</div>
                </div>
                <div className="metric-tile">
                  <div className="metric-kicker">Tools</div>
                  <div className="mt-2 text-3xl font-semibold text-[#1e2b27]">{skill.tools?.length || 0}</div>
                </div>
                <div className="metric-tile">
                  <div className="metric-kicker">Features</div>
                  <div className="mt-2 text-3xl font-semibold text-[#1e2b27]">{skill.features?.length || 0}</div>
                </div>
              </div>

              {skill.tools?.length > 0 && (
                <div className="mt-6">
                  <div className="text-sm font-semibold uppercase tracking-[0.14em] text-[#7a8983]">Tooling</div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {skill.tools.map((tool: string) => (
                      <span key={tool} className="app-chip bg-white text-[#1e2b27] shadow-[0_10px_24px_rgba(30,43,39,0.06)]">
                        <Wrench className="h-3.5 w-3.5 text-[#ef7e56]" />
                        {tool}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {skill.features?.length > 0 && (
                <div className="mt-5 flex flex-wrap gap-2">
                  {skill.features.map((feature: string) => (
                    <span key={feature} className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">
                      {feature}
                    </span>
                  ))}
                </div>
              )}

              {skill.id === 'vision_analyst' && (
                <div className="mt-6 section-card-muted p-4">
                  <div className="flex items-start gap-3">
                    <Eye className="mt-0.5 h-4 w-4 text-[#0f8a72]" />
                    <div className="text-sm leading-7 text-[#576762]">
                      此节点面向 TEM/SEM、动力学曲线和示意图。模型切换应与“模型中枢”页中的视觉模型配置同步查看。
                    </div>
                  </div>
                </div>
              )}

              {skill.id === 'validator_fusion' && (
                <div className="mt-6 section-card-muted p-4">
                  <div className="flex items-start gap-3">
                    <AlertCircle className="mt-0.5 h-4 w-4 text-[#ef7e56]" />
                    <div className="text-sm leading-7 text-[#576762]">
                      该阶段负责比较文本抽取与视觉抽取结果，并把冲突字段送入人工审核队列。
                    </div>
                  </div>
                </div>
              )}
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
