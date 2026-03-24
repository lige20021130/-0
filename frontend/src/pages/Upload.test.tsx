import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import { vi } from 'vitest';
import { describe, expect, it, beforeEach } from 'vitest';

import Upload from './Upload';
import { renderWithProviders } from '../test/render';

const navigateMock = vi.fn();
vi.mock('axios');
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => navigateMock,
  };
});

const mockedPost = vi.mocked(axios.post);

describe('Upload page', () => {
  beforeEach(() => {
    navigateMock.mockReset();
    mockedPost.mockReset();
    sessionStorage.clear();
  });

  it('stores the backend ws_url and navigates to the process page after upload', async () => {
    mockedPost.mockResolvedValue({
      data: {
        pipeline_id: 'pipe-001',
        ws_url: 'wss://proxy.example.com/ws/pipeline/pipe-001',
      },
    });

    renderWithProviders(<Upload />);

    const fileInput = screen.getByLabelText(/点击选择待处理 PDF/i, { selector: 'input' });
    const file = new File(['fake pdf'], 'paper.pdf', { type: 'application/pdf' });

    await userEvent.upload(fileInput, file);
    await userEvent.click(screen.getByRole('button', { name: /开始处理/i }));

    await waitFor(() => {
      expect(mockedPost).toHaveBeenCalledTimes(1);
    });

    expect(sessionStorage.getItem('nanozyme-ws-url:pipe-001')).toBe('wss://proxy.example.com/ws/pipeline/pipe-001');
    expect(navigateMock).toHaveBeenCalledWith('/process/pipe-001', {
      state: { wsUrl: 'wss://proxy.example.com/ws/pipeline/pipe-001' },
    });
  });
});
