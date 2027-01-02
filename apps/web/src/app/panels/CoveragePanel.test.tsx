import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({
  stats: {
    coveragePct: 50,
    testedHosts: 1,
    totalHosts: 2,
    totalHits: 3,
  },
  hosts: [
    {
      hostId: 'h1',
      host: 'app.acme.io',
      ip: '10.0.0.10',
      tested: true,
      tools: ['nmap'],
      hits: 3,
    },
    {
      hostId: 'h2',
      host: 'db.acme.io',
      ip: '10.0.0.20',
      tested: false,
      tools: [],
      hits: 0,
    },
  ],
}));

vi.mock('@/features/hooks', () => ({
  useCoverageStats: () => ({ data: h.stats, isLoading: false, isError: false, refetch: vi.fn() }),
  useCoverageHosts: () => ({ data: h.hosts, isLoading: false, isError: false, refetch: vi.fn() }),
}));

import { CoveragePanel } from './CoveragePanel';

beforeEach(() => {
  useUI.setState({ activeSessionId: 'ses-1' });
});

afterEach(() => {
  useUI.setState({ activeSessionId: null });
});

it('shows Tested and Not tested text next to the status dot', () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <CoveragePanel />
    </QueryClientProvider>,
  );

  const testedRow = screen.getByText('app.acme.io').closest('tr') as HTMLElement;
  const untestedRow = screen.getByText('db.acme.io').closest('tr') as HTMLElement;

  expect(within(testedRow).getByText('Tested')).toBeInTheDocument();
  expect(within(untestedRow).getByText('Not tested')).toBeInTheDocument();
});
