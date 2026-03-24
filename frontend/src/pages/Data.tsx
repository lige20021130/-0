import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import {
  Activity,
  ChevronRight,
  Database,
  Download,
  FileText,
  Search,
} from 'lucide-react';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

function normalizeText(value: unknown): string {
  if (Array.isArray(value)) {
    return value.join(' ').toLowerCase();
  }
  return String(value || '').toLowerCase();
}

export default function Data() {
  const [searchTerm, setSearchTerm] = useState('');
  const [filterType, setFilterType] = useState<'all' | 'nanozyme' | 'activity'>('all');
  const [filterValue, setFilterValue] = useState('');
  const normalizedSearchTerm = searchTerm.trim().toLowerCase();

  const { data: papersData, isLoading } = useQuery({
    queryKey: ['papers', filterType, filterValue],
    queryFn: async () => {
      if (filterType === 'nanozyme' && filterValue) {
        const { data } = await axios.get(`${API_BASE}/api/v1/query/nanozyme-type/${filterValue}`);
        return data;
      }
      if (filterType === 'activity' && filterValue) {
        const { data } = await axios.get(`${API_BASE}/api/v1/query/activity/${filterValue}`);
        return data;
      }
      const { data } = await axios.get(`${API_BASE}/api/v1/papers`, {
        params: { limit: 50 },
      });
      return data;
    },
  });

  const sourcePapers = Array.isArray(papersData) ? papersData : papersData?.data || [];

  const papers = normalizedSearchTerm
    ? sourcePapers.filter((paper: any) => {
        const haystacks = [
          paper.title,
          paper.journal,
          paper.doi,
          paper.pmid,
          paper.nanozyme_type,
          paper.application_field,
          paper.enzyme_mimicking,
          paper.authors,
        ].map(normalizeText);

        return haystacks.some((value) => value.includes(normalizedSearchTerm));
      })
    : sourcePapers;

  const handleExport = async (kind: 'excel' | 'csv' | 'jsonl') => {
    try {
      const endpoint = kind === 'excel' ? 'excel' : kind;
      const filename = kind === 'excel'
        ? 'nanozyme_data.xlsx'
        : kind === 'csv'
          ? 'nanozyme_structured_dataset.csv'
          : 'nanozyme_structured_dataset.jsonl';

      const response = await axios.get(`${API_BASE}/api/v1/export/${endpoint}`, {
        responseType: 'blob',
      });

      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', filename);
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (error) {
      alert('导出失败');
    }
  };

  return (
    <div className="section-grid">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.1fr_0.9fr]">
          <div className="space-y-5">
            <div className="eyebrow">
              <Database className="h-3.5 w-3.5" />
              Evidence Ledger
            </div>
            <div>
              <h1 className="display-title text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                用更直接的方式浏览抽取结果、筛选证据，并导出结构化数据集。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#566660]">
                搜索框现在会对已加载结果做真实过滤，不再只是触发无效请求；类型和活性筛选仍然优先走后端接口。
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="metric-tile">
                <div className="metric-kicker">Loaded Rows</div>
                <div className="mt-2 display-title text-4xl font-semibold text-[#1e2b27]">{sourcePapers.length}</div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Filtered Rows</div>
                <div className="mt-2 display-title text-4xl font-semibold text-[#1e2b27]">{papers.length}</div>
              </div>
              <div className="metric-tile">
                <div className="metric-kicker">Mode</div>
                <div className="mt-2 text-xl font-semibold text-[#1e2b27]">
                  {filterType === 'all' ? '全量检索' : filterType === 'nanozyme' ? '纳米酶筛选' : '活性筛选'}
                </div>
              </div>
            </div>
          </div>

          <div className="section-card p-5 md:p-6">
            <div className="metric-kicker">Export Desk</div>
            <h2 className="display-title mt-3 text-3xl font-semibold text-[#1e2b27]">导出结构化结果</h2>
            <p className="mt-3 text-sm leading-7 text-[#596963]">
              当前导出按钮仍对全部已存记录生效，适合在确认抽取结果后形成外部分析用的数据集。
            </p>
            <div className="mt-6 grid gap-3">
              <button onClick={() => handleExport('excel')} className="app-button app-button-primary justify-between">
                <span className="flex items-center gap-2">
                  <Download className="h-4 w-4" />
                  导出 Excel
                </span>
                <span className="text-xs uppercase tracking-[0.16em] text-white/70">xlsx</span>
              </button>
              <button onClick={() => handleExport('csv')} className="app-button app-button-secondary justify-between">
                <span className="flex items-center gap-2">
                  <Download className="h-4 w-4" />
                  导出 CSV
                </span>
                <span className="text-xs uppercase tracking-[0.16em] text-[#6d7b76]">csv</span>
              </button>
              <button onClick={() => handleExport('jsonl')} className="app-button app-button-secondary justify-between">
                <span className="flex items-center gap-2">
                  <Download className="h-4 w-4" />
                  导出 JSONL
                </span>
                <span className="text-xs uppercase tracking-[0.16em] text-[#6d7b76]">jsonl</span>
              </button>
            </div>
          </div>
        </div>
      </section>

      <section className="section-card p-5 md:p-6">
        <div className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
          <div>
            <div className="eyebrow">Query Console</div>
            <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">检索与过滤</h2>
          </div>
          <div className="grid gap-3 md:grid-cols-[1fr_180px_220px] xl:min-w-[760px]">
            <div className="relative">
              <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-[#76847f]" />
              <input
                type="text"
                placeholder="搜索标题、作者、期刊、DOI、PMID 或抽取字段..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="app-input pl-11"
              />
            </div>
            <select
              value={filterType}
              onChange={(e) => setFilterType(e.target.value as 'all' | 'nanozyme' | 'activity')}
              className="app-select"
            >
              <option value="all">全部</option>
              <option value="nanozyme">纳米酶类型</option>
              <option value="activity">酶模拟活性</option>
            </select>
            <input
              type="text"
              placeholder={filterType === 'nanozyme' ? '如: Fe3O4' : filterType === 'activity' ? '如: POD' : '筛选值可留空'}
              value={filterValue}
              onChange={(e) => setFilterValue(e.target.value)}
              disabled={filterType === 'all'}
              className="app-input disabled:cursor-not-allowed disabled:opacity-55"
            />
          </div>
        </div>
      </section>

      <section className="section-card overflow-hidden">
        {isLoading ? (
          <div className="p-6">
            <div className="grid gap-4">
              {[1, 2, 3, 4].map((item) => (
                <div key={item} className="section-card-muted animate-pulse p-5">
                  <div className="h-4 w-40 rounded bg-[#dfd8cd]" />
                  <div className="mt-4 h-3 w-64 rounded bg-[#ece4d9]" />
                  <div className="mt-5 h-14 rounded bg-[#ece4d9]" />
                </div>
              ))}
            </div>
          </div>
        ) : papers.length === 0 ? (
          <div className="px-6 py-16 text-center">
            <FileText className="mx-auto h-14 w-14 text-[#c1b8ac]" />
            <div className="mt-4 text-2xl font-semibold text-[#1e2b27]">没有匹配结果</div>
            <div className="mt-2 text-sm leading-7 text-[#62716c]">
              可以清空搜索词，或切换到其他筛选模式重新检索。
            </div>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-4 border-b border-[#22342d]/8 px-6 py-4">
              <div className="text-sm text-[#5f6f69]">
                当前展示 <span className="font-semibold text-[#1e2b27]">{papers.length}</span> 条记录
              </div>
              <div className="flex flex-wrap gap-2">
                {normalizedSearchTerm && (
                  <span className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">搜索: {searchTerm}</span>
                )}
                {filterType !== 'all' && filterValue && (
                  <span className="app-chip bg-[#ef7e56]/10 text-[#b55230]">{filterType}: {filterValue}</span>
                )}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="app-table min-w-[980px]">
                <thead>
                  <tr>
                    <th>文献</th>
                    <th>纳米酶</th>
                    <th>酶活性</th>
                    <th>应用</th>
                    <th>置信度</th>
                    <th aria-label="details" />
                  </tr>
                </thead>
                <tbody>
                  {papers.map((paper: any, index: number) => (
                    <tr key={`${paper.paper_id || paper.title}-${index}`}>
                      <td>
                        <div className="max-w-md">
                          <div className="font-semibold text-[#1e2b27]">{paper.title || '无标题'}</div>
                          <div className="mt-1 text-sm text-[#5f6f69]">
                            {[paper.journal, paper.year].filter(Boolean).join(' · ') || '未记录期刊年份'}
                          </div>
                          <div className="mt-2 text-xs leading-6 text-[#73827d]">
                            {Array.isArray(paper.authors) ? paper.authors.join(', ') : paper.authors || '作者信息缺失'}
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">
                          <Database className="h-3.5 w-3.5" />
                          {paper.nanozyme_type || '-'}
                        </div>
                      </td>
                      <td>
                        <div className="flex max-w-[220px] flex-wrap gap-2">
                          {Array.isArray(paper.enzyme_mimicking)
                            ? paper.enzyme_mimicking.slice(0, 3).map((item: string) => (
                                <span key={item} className="app-chip bg-[#ef7e56]/10 text-[#b55230]">
                                  <Activity className="h-3.5 w-3.5" />
                                  {item}
                                </span>
                              ))
                            : paper.enzyme_mimicking && (
                                <span className="app-chip bg-[#ef7e56]/10 text-[#b55230]">
                                  <Activity className="h-3.5 w-3.5" />
                                  {paper.enzyme_mimicking}
                                </span>
                              )}
                          {!paper.enzyme_mimicking && <span className="text-sm text-[#788782]">-</span>}
                        </div>
                      </td>
                      <td>
                        <div className="text-sm text-[#566660]">{paper.application_field || '-'}</div>
                      </td>
                      <td>
                        <div className="flex items-center gap-3">
                          <div className="h-2.5 w-24 overflow-hidden rounded-full bg-[#ddd6ca]">
                            <div
                              className="h-full rounded-full bg-[linear-gradient(90deg,#0f8a72,#c9a227)]"
                              style={{ width: `${(paper.overall_confidence || 0) * 100}%` }}
                            />
                          </div>
                          <span className="text-sm font-semibold text-[#1e2b27]">
                            {Math.round((paper.overall_confidence || 0) * 100)}%
                          </span>
                        </div>
                      </td>
                      <td>
                        <button className="flex h-10 w-10 items-center justify-center rounded-2xl border border-[#22342d]/10 bg-white/80 text-[#7a8782] transition hover:border-[#0f8a72]/25 hover:text-[#0f8a72]">
                          <ChevronRight className="h-5 w-5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
