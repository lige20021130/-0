import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import axios from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import Data from './Data';
import { renderWithProviders } from '../test/render';

vi.mock('axios');

const mockedGet = vi.mocked(axios.get);

describe('Data page', () => {
  beforeEach(() => {
    mockedGet.mockReset();
  });

  it('filters loaded results using the search box', async () => {
    mockedGet.mockResolvedValue({
      data: {
        data: [
          {
            paper_id: 'paper-1',
            title: 'Fe3O4 nanozyme for glucose sensing',
            journal: 'Nano Letters',
            year: 2026,
            authors: ['Alice'],
            nanozyme_type: 'Fe3O4',
            application_field: 'biosensor',
            enzyme_mimicking: 'POD',
            overall_confidence: 0.92,
          },
          {
            paper_id: 'paper-2',
            title: 'CeO2 catalyst for antibacterial assay',
            journal: 'Materials Today',
            year: 2025,
            authors: ['Bob'],
            nanozyme_type: 'CeO2',
            application_field: 'antibacterial',
            enzyme_mimicking: 'CAT',
            overall_confidence: 0.74,
          },
        ],
      },
    });

    renderWithProviders(<Data />);

    expect(await screen.findByText(/Fe3O4 nanozyme for glucose sensing/i)).toBeInTheDocument();
    expect(screen.getByText(/CeO2 catalyst for antibacterial assay/i)).toBeInTheDocument();

    await userEvent.type(screen.getByPlaceholderText(/搜索标题、作者、期刊、DOI、PMID/i), 'glucose');

    await waitFor(() => {
      expect(screen.getByText(/Fe3O4 nanozyme for glucose sensing/i)).toBeInTheDocument();
      expect(screen.queryByText(/CeO2 catalyst for antibacterial assay/i)).not.toBeInTheDocument();
    });
  });
});
