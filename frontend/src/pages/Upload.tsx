import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileText, Upload as UploadIcon, Wand2, X } from 'lucide-react';
import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

const checklist = [
  '支持单篇或多篇 PDF 批量投递。',
  '上传完成后立即进入统一 orchestrator 流程。',
  '处理页会通过 WebSocket 实时跟踪五个阶段。',
];

export default function Upload() {
  const navigate = useNavigate();
  const [files, setFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files;
    if (selected) {
      setFiles(Array.from(selected));
    }
  };

  const handleRemoveFile = (index: number) => {
    setFiles(files.filter((_, i) => i !== index));
  };

  const handleUpload = async () => {
    if (files.length === 0) return;

    setUploading(true);
    setProgress(0);

    try {
      let lastPipelineId: string | undefined;
      let lastPipelineWsUrl: string | undefined;
      for (let i = 0; i < files.length; i++) {
        const formData = new FormData();
        formData.append('file', files[i]);

        const { data } = await axios.post(`${API_BASE}/api/v1/papers/upload`, formData, {
          headers: { 'Content-Type': 'multipart/form-data' },
          onUploadProgress: (e) => {
            const total = e.total ?? files[i].size;
            const percent = total > 0 ? Math.round((e.loaded / total) * 100) : 0;
            setProgress(Math.round(((i + percent / 100) / files.length) * 100));
          },
        });

        if (data.pipeline_id) {
          lastPipelineId = data.pipeline_id;
        }
        if (data.pipeline_id && data.ws_url) {
          lastPipelineWsUrl = data.ws_url;
          sessionStorage.setItem(`nanozyme-ws-url:${data.pipeline_id}`, data.ws_url);
        }
      }
      if (lastPipelineId) {
        navigate(`/process/${lastPipelineId}`, {
          state: lastPipelineWsUrl ? { wsUrl: lastPipelineWsUrl } : undefined,
        });
      }
    } catch (error) {
      console.error('Upload failed:', error);
      alert('上传失败，请重试');
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="section-grid">
      <section className="page-hero p-6 md:p-8">
        <div className="relative z-10 grid gap-8 xl:grid-cols-[1.08fr_0.92fr]">
          <div className="space-y-5">
            <div className="eyebrow">
              <UploadIcon className="h-3.5 w-3.5" />
              Ingestion Studio
            </div>
            <div>
              <h1 className="display-title text-4xl font-semibold leading-tight text-[#1e2b27] md:text-5xl">
                把待处理文献投进统一入口，后续抽取链路都在这里开始。
              </h1>
              <p className="mt-4 max-w-2xl text-base leading-8 text-[#52625c] md:text-lg">
                页面会把 PDF 送到后端上传接口，并保留后端返回的代理安全 `ws_url`，确保处理页在反向代理或 HTTPS 环境下仍能连到正确的实时通道。
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              {checklist.map((item) => (
                <div key={item} className="metric-tile text-sm leading-6 text-[#576762]">
                  {item}
                </div>
              ))}
            </div>
          </div>

          <div className="section-card p-5 md:p-6">
            <div className="metric-kicker">Queue Snapshot</div>
            <div className="mt-3 display-title text-3xl font-semibold text-[#1e2b27]">{files.length}</div>
            <div className="mt-1 text-sm text-[#5c6c66]">待投递文件</div>
            <div className="mt-5 space-y-3">
              <div className="section-card-muted p-4">
                <div className="flex items-center gap-3">
                  <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#0f8a72]/12 text-[#0f8a72]">
                    <Wand2 className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="font-semibold text-[#1e2b27]">自动创建 pipeline_id</div>
                    <div className="mt-1 text-sm text-[#5f6f69]">上传成功后后台会立即启动任务。</div>
                  </div>
                </div>
              </div>
              <div className="section-card-muted p-4">
                <div className="text-sm leading-7 text-[#566660]">
                  如果你批量上传多个文件，页面会在全部投递完成后自动跳到最后一个任务的处理视图。
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="grid gap-5 xl:grid-cols-[1.1fr_0.9fr]">
        <div className="section-card p-5 md:p-6">
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="eyebrow">Dropzone</div>
              <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">上传区</h2>
            </div>
            <span className="app-chip bg-[#0f8a72]/10 text-[#0f8a72]">PDF only</span>
          </div>

          <label className="mt-6 flex min-h-[280px] cursor-pointer flex-col items-center justify-center rounded-[1.8rem] border border-dashed border-[#0f8a72]/30 bg-[linear-gradient(135deg,rgba(15,138,114,0.08),rgba(255,255,255,0.8),rgba(239,126,86,0.08))] px-6 py-10 text-center transition hover:border-[#0f8a72]/45 hover:shadow-[0_22px_40px_rgba(15,138,114,0.12)]">
            <div className="flex h-20 w-20 items-center justify-center rounded-[2rem] bg-white/80 text-[#0f8a72] shadow-[0_16px_32px_rgba(30,43,39,0.08)]">
              <UploadIcon className="h-8 w-8" />
            </div>
            <div className="mt-6 text-2xl font-semibold text-[#1e2b27]">点击选择待处理 PDF</div>
            <div className="mt-2 max-w-lg text-sm leading-7 text-[#5b6b65]">
              支持多文件上传。选中后不会立即提交，只有点击下方按钮才会把文献送入处理管线。
            </div>
            <div className="mt-5 app-button app-button-secondary">浏览文件</div>
            <input
              type="file"
              accept=".pdf"
              multiple
              onChange={handleFileSelect}
              className="hidden"
            />
          </label>

          {uploading && (
            <div className="mt-6 section-card-muted p-4">
              <div className="flex items-center justify-between gap-3">
                <div className="text-sm font-semibold text-[#1e2b27]">上传中</div>
                <div className="text-sm text-[#5c6c66]">{progress}%</div>
              </div>
              <div className="mt-3 h-3 overflow-hidden rounded-full bg-[#e4ddd2]">
                <div
                  className="h-full rounded-full bg-[linear-gradient(90deg,#0f8a72,#ef7e56)] transition-all"
                  style={{ width: `${progress}%` }}
                />
              </div>
            </div>
          )}
        </div>

        <div className="section-card p-5 md:p-6">
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="eyebrow">Selected Files</div>
              <h2 className="display-title mt-4 text-3xl font-semibold text-[#1e2b27]">待处理列表</h2>
            </div>
            <span className="app-chip bg-[#ef7e56]/10 text-[#b55230]">{files.length} files</span>
          </div>

          {files.length === 0 ? (
            <div className="mt-6 rounded-[1.6rem] border border-dashed border-[#22342d]/12 bg-white/55 px-6 py-12 text-center">
              <FileText className="mx-auto h-12 w-12 text-[#b7aea2]" />
              <div className="mt-4 text-lg font-semibold text-[#1e2b27]">还没有选择文件</div>
              <div className="mt-2 text-sm leading-7 text-[#61716b]">
                从左侧上传区选择 PDF 后，这里会展示队列和文件体积。
              </div>
            </div>
          ) : (
            <div className="mt-6 space-y-3">
              {files.map((file, index) => (
                <div key={`${file.name}-${index}`} className="section-card-muted flex items-center justify-between gap-4 p-4">
                  <div className="flex min-w-0 items-center gap-4">
                    <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-white text-[#ef7e56]">
                      <FileText className="h-5 w-5" />
                    </div>
                    <div className="min-w-0">
                      <div className="truncate font-semibold text-[#1e2b27]">{file.name}</div>
                      <div className="mt-1 text-sm text-[#5f6f69]">{(file.size / 1024 / 1024).toFixed(2)} MB</div>
                    </div>
                  </div>
                  <button
                    onClick={() => handleRemoveFile(index)}
                    className="flex h-10 w-10 items-center justify-center rounded-2xl border border-[#22342d]/10 bg-white/80 text-[#7a8782] transition hover:border-[#ef7e56]/25 hover:text-[#ef7e56]"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
          )}

          <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-sm text-[#5f6f69]">
              {files.length > 0 ? `准备上传 ${files.length} 个文件` : '请选择至少一个 PDF 文件'}
            </div>
            <button
              onClick={handleUpload}
              disabled={files.length === 0 || uploading}
              className="app-button app-button-primary disabled:cursor-not-allowed disabled:opacity-50"
            >
              {uploading ? '上传中...' : '开始处理'}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
