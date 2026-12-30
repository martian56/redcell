import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { FindingHistoryEntry } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  api: {
    findings: {
      history: vi.fn(),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { FindingHistory } from './FindingHistory';

function show(findingId: string | null) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <FindingHistory findingId={findingId} />
    </QueryClientProvider>,
  );
}

describe('FindingHistory', () => {
  it('renders loading, entries with actor and diffs, and hides internal IDs', async () => {
    const entries: FindingHistoryEntry[] = [
      {
        id: 'fh-secret-id',
        findingId: 'RC-99',
        sessionId: 'ses-99',
        action: 'edited',
        actor: 'admin',
        changes: {
          severity: { from: 'medium', to: 'high' },
          status: { from: 'candidate', to: 'accepted_risk' },
        },
        createdAt: '2026-12-29T10:15:00.000Z',
      },
    ];
    h.api.findings.history.mockResolvedValueOnce(entries);
    show('RC-99');

    expect(screen.getByText('Loading history...')).toBeInTheDocument();
    expect(await screen.findByText('Edited finding')).toBeInTheDocument();
    expect(screen.getByText('admin')).toBeInTheDocument();
    expect(screen.getByText('Medium')).toBeInTheDocument();
    expect(screen.getByText('High')).toBeInTheDocument();
    expect(screen.getByText('Candidate')).toBeInTheDocument();
    expect(screen.getByText('Accepted Risk')).toBeInTheDocument();
    expect(screen.queryByText('fh-secret-id')).not.toBeInTheDocument();
  });

  it('renders empty state when no history exists', async () => {
    h.api.findings.history.mockResolvedValueOnce([]);
    show('RC-1');
    expect(await screen.findByText('No changes recorded yet.')).toBeInTheDocument();
  });

  it('renders load error with retry when history fails', async () => {
    h.api.findings.history.mockRejectedValueOnce(new Error('network error'));
    show('RC-2');
    expect(await screen.findByText(/Could not load the finding history/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });
});
