import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type Report } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  ui: { activeSessionId: 'ses-acme' as string | null },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client, fileDownloadUrl: (id: string) => `/files/${id}` }));
vi.mock('@/store/ui', () => ({ useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui) }));

import { ReportsPanel } from './ReportsPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ReportsPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
});

describe('ReportsPanel', () => {
  it('names the report in the label of its delete button', async () => {
    const report: Report = {
      id: 'rep-1',
      sessionId: 'ses-acme',
      title: 'Acme Security Report',
      format: 'pdf',
      formats: ['pdf'],
      status: 'ready',
      artifacts: { pdf: 'file-1' },
      createdAt: '2026-12-01T10:00:00Z',
    };
    vi.spyOn(h.client.reports, 'list').mockResolvedValue([report]);
    const remove = vi.spyOn(h.client.reports, 'remove').mockResolvedValue(undefined);
    renderPanel();
    fireEvent.click(await screen.findByRole('button', { name: 'Delete Acme Security Report' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith('rep-1'));
  });
});
