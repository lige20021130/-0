import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, ClipboardList, Edit3 } from 'lucide-react';
import { useState } from 'react';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

type ReviewTask = {
  review_task_id: string;
  paper_id: string;
  field_name: string;
  proposed_value: string | null;
  proposed_status: string;
  state: string;
  created_at: string;
};

export default function Reviews() {
  const [selected, setSelected] = useState<string | null>(null);
  const { data, refetch } = useQuery({
    queryKey: ['reviews'],
    queryFn: async () => {
      const response = await axios.get(`${API_BASE}/api/v1/reviews`, {
        params: { state: 'pending' },
      });
      return response.data;
    },
  });

  const { data: detail } = useQuery({
    queryKey: ['review-detail', selected],
    enabled: !!selected,
    queryFn: async () => {
      const response = await axios.get(`${API_BASE}/api/v1/reviews/${selected}`);
      return response.data.data;
    },
  });

  const tasks: ReviewTask[] = data?.data || [];

  async function resolve(decision: 'confirm' | 'edit', finalStatus: string, finalValue?: string | null) {
    if (!selected) return;
    await axios.post(`${API_BASE}/api/v1/reviews/${selected}/resolve`, {
      reviewer: 'frontend',
      decision,
      final_status: finalStatus,
      final_value: finalValue ?? detail?.proposed_value,
    });
    await refetch();
    setSelected(null);
  }

  return (
    <div className="section-grid">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.08fr_0.92fr]">
          <div className="space-y-5">
            <div className="eyebrow">
              <ClipboardList className="h-3.5 w-3.5" />
              Review Desk
            </div>
            <div>
              <h1 className="display-title text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                把冲突字段拉回人工视野，在落库后的最后一环做明确判定。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#566660]">
                当前页面只展示待处理的 P0 审核任务。确认或改写后，会调用后端 resolve 接口并把最终状态回写到 canonical 文档。
              </p>
            </div>
          </div>

          <div className="section-card p-5 md:p-6">
            <div className="metric-kicker">Pending Queue</div>
            <div className="mt-3 display-title text-5xl font-semibold text-[#1e2b27]">{tasks.length}</div>
            <div className="mt-1 text-sm text-[#5c6c66]">待人工确认的字段</div>
            <div className="mt-5 section-card-muted p-4 text-sm leading-7 text-[#586862]">
              审核任务通常来自 `conflicted` 或高风险 `ambiguous` 字段，尤其是角色判断和动力学参数。
            </div>
          </div>
        </div>
      </section>

      <section className="grid gap-5 xl:grid-cols-[1.05fr_0.95fr]">
        <div className="section-card overflow-hidden">
          <div className="border-b border-[#22342d]/8 px-5 py-5 md:px-6">
            <div className="eyebrow">Pending Tasks</div>
            <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">审核队列</h2>
          </div>
          <div className="divide-y divide-[#22342d]/8">
            {tasks.length === 0 ? (
              <div className="px-6 py-16 text-center">
                <CheckCircle2 className="mx-auto h-14 w-14 text-[#0f8a72]" />
                <div className="mt-4 text-2xl font-semibold text-[#1e2b27]">当前没有待审核项</div>
                <div className="mt-2 text-sm leading-7 text-[#62716c]">
                  如果后续有冲突字段生成，新的记录会自动出现在这里。
                </div>
              </div>
            ) : (
              tasks.map((task) => (
                <button
                  key={task.review_task_id}
                  onClick={() => setSelected(task.review_task_id)}
                  className={`w-full px-5 py-4 text-left transition hover:bg-[#fff8ee] md:px-6 ${
                    selected === task.review_task_id ? 'bg-[#fff5eb]' : ''
                  }`}
                >
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[#1e2b27]">{task.paper_id}</span>
                        <span className="app-chip bg-[#ef7e56]/10 text-[#b55230]">{task.field_name}</span>
                        <span className="app-chip bg-[#c9a227]/14 text-[#866d1c]">{task.proposed_status}</span>
                      </div>
                      <div className="mt-2 text-sm leading-6 text-[#586862]">{task.proposed_value || '无建议值'}</div>
                    </div>
                    <div className="text-xs uppercase tracking-[0.12em] text-[#7d8b86]">
                      {new Date(task.created_at).toLocaleString()}
                    </div>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>

        <div className="section-card p-5 md:p-6">
          <div className="eyebrow">Detail Pane</div>
          <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">审核详情</h2>

          {!detail ? (
            <div className="mt-8 rounded-[1.6rem] border border-dashed border-[#22342d]/12 bg-white/55 px-6 py-12 text-center">
              <AlertTriangle className="mx-auto h-12 w-12 text-[#c0b6ab]" />
              <div className="mt-4 text-xl font-semibold text-[#1e2b27]">选择左侧一条审核项</div>
              <div className="mt-2 text-sm leading-7 text-[#62716c]">
                系统会展示建议值、问题描述和 evidence id，方便你做最终裁决。
              </div>
            </div>
          ) : (
            <div className="mt-6 space-y-4">
              <div className="section-card-muted p-4">
                <div className="text-xs uppercase tracking-[0.12em] text-[#7b8983]">Field</div>
                <div className="mt-2 text-xl font-semibold text-[#1e2b27]">{detail.field_name}</div>
              </div>
              <div className="section-card-muted p-4">
                <div className="text-xs uppercase tracking-[0.12em] text-[#7b8983]">Proposed Value</div>
                <div className="mt-2 text-sm leading-7 text-[#586862]">{detail.proposed_value || '-'}</div>
              </div>
              <div className="section-card-muted p-4">
                <div className="text-xs uppercase tracking-[0.12em] text-[#7b8983]">Issues</div>
                <div className="mt-2 text-sm leading-7 text-[#586862]">{detail.issues_json || '-'}</div>
              </div>
              <div className="section-card-muted p-4">
                <div className="text-xs uppercase tracking-[0.12em] text-[#7b8983]">Evidence IDs</div>
                <div className="mt-2 break-all font-mono text-xs leading-6 text-[#677772]">{detail.evidence_ids || '-'}</div>
              </div>

              <div className="grid gap-3 md:grid-cols-3">
                <button
                  onClick={() => resolve('confirm', 'human_confirmed')}
                  className="app-button app-button-primary"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  Confirm
                </button>
                <button
                  onClick={() => resolve('edit', 'not_reported')}
                  className="app-button app-button-secondary"
                >
                  <Edit3 className="h-4 w-4" />
                  Set not_reported
                </button>
                <button
                  onClick={() => resolve('edit', 'ambiguous', detail.proposed_value || null)}
                  className="app-button app-button-warm"
                >
                  <AlertTriangle className="h-4 w-4" />
                  Set ambiguous
                </button>
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
