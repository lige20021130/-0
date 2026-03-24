import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import Process from './Process';

type MessageHandler = ((event: { data: string }) => void) | null;

class MockWebSocket {
  static instances: MockWebSocket[] = [];

  url: string;
  onopen: (() => void) | null = null;
  onmessage: MessageHandler = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  close() {}

  emitOpen() {
    this.onopen?.();
  }

  emitMessage(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
}

describe('Process page', () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('prefers the backend-provided ws_url and renders pipeline updates', async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter
          initialEntries={[
            {
              pathname: '/process/pipe-123',
              state: { wsUrl: 'wss://proxy.example.com/ws/pipeline/pipe-123' },
            },
          ]}
        >
          <Routes>
            <Route path="/process/:pipelineId" element={<Process />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(MockWebSocket.instances[0]?.url).toBe('wss://proxy.example.com/ws/pipeline/pipe-123');

    act(() => {
      MockWebSocket.instances[0].emitOpen();
      MockWebSocket.instances[0].emitMessage({
        type: 'pipeline_update',
        pipeline_id: 'pipe-123',
        data: {
          pipeline_id: 'pipe-123',
          overall_status: 'running',
          agents: {
            ingestion: { status: 'done', progress: 100, message: '文档解析完成' },
            text_mining: { status: 'running', progress: 40, message: '正在抽取证据' },
            vision_analyst: { status: 'pending', progress: 0 },
            validator_fusion: { status: 'pending', progress: 0 },
            database: { status: 'pending', progress: 0 },
          },
        },
      });
    });

    expect(await screen.findByText(/处理进度已经和后台对齐/i)).toBeInTheDocument();
    expect(screen.getByText(/实时连接/i)).toBeInTheDocument();
    expect(screen.getByText(/文档预处理/i)).toBeInTheDocument();
    expect(screen.getByText(/正在抽取证据/i)).toBeInTheDocument();
  });
});
