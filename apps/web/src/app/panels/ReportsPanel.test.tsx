import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const h = vi.hoisted(() => ({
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
vi.mock('@/components/ui/toast', () => ({ toast: vi.fn() }));

import { ReportsPanel } from './ReportsPanel';

describe('ReportsPanel', () => {
  it('labels the report title field while keeping the default title placeholder', async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ReportsPanel />
      </QueryClientProvider>,
    );

    const input = await screen.findByLabelText('Report title');
    expect(input).toBeInTheDocument();
    await vi.waitFor(() =>
      expect(input).toHaveAttribute('placeholder', 'Acme web - Security Assessment Report'),
    );
  });
});
