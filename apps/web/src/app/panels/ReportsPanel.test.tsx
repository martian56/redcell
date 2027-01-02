import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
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
  it('groups report format toggles and exposes aria-pressed state', () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ReportsPanel />
      </QueryClientProvider>,
    );

    const group = screen.getByRole('group', { name: 'Report formats' });
    const pdf = within(group).getByRole('button', { name: /pdf/i });
    const json = within(group).getByRole('button', { name: /json/i });
    const sarif = within(group).getByRole('button', { name: /sarif/i });

    expect(pdf).toHaveAttribute('aria-pressed', 'true');
    expect(json).toHaveAttribute('aria-pressed', 'true');
    expect(sarif).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(pdf);
    expect(pdf).toHaveAttribute('aria-pressed', 'false');
    expect(json).toHaveAttribute('aria-pressed', 'true');
    expect(sarif).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(pdf);
    expect(pdf).toHaveAttribute('aria-pressed', 'true');
  });
});
