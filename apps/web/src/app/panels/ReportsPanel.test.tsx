import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const h = vi.hoisted(() => ({
  toast: vi.fn(),
  api: {
    sessions: { get: vi.fn(async () => ({ id: 'ses-1', name: 'Acme web', kind: 'general' })) },
    findings: { list: vi.fn(async () => []) },
    reports: {
      list: vi.fn(async () => []),
      create: vi.fn(async () => ({ id: 'rep-1' })),
      remove: vi.fn(async () => undefined),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api, fileDownloadUrl: () => '#' }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: 'ses-1' }),
}));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { ReportsPanel } from './ReportsPanel';

describe('ReportsPanel', () => {
  it('shows the unified toast message when generating a report', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ReportsPanel />
      </QueryClientProvider>,
    );

    const generateBtn = screen.getByRole('button', { name: 'Generate' });
    fireEvent.click(generateBtn);

    await waitFor(() =>
      expect(h.toast).toHaveBeenCalledWith(
        'Report started. It will appear in the list when it is ready.',
        'success',
      ),
    );
  });
});
