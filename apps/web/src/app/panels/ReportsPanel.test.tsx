import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { Report } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  reportsQuery: {
    data: undefined as Report[] | undefined,
    isLoading: true,
    isError: false,
    refetch: vi.fn(),
  },
}));

vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: 'ses-1' }),
}));
vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: undefined }),
  useFindings: () => ({ data: [] }),
  useReports: () => h.reportsQuery,
  useCreateReport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDeleteReport: () => ({ mutate: vi.fn(), isPending: false }),
}));

import { ReportsPanel } from './ReportsPanel';

beforeEach(() => {
  h.reportsQuery = {
    data: undefined,
    isLoading: true,
    isError: false,
    refetch: vi.fn(),
  };
});

it('shows a spinner instead of No reports yet while reports are loading', () => {
  const { container } = render(<ReportsPanel />);
  expect(container.querySelector('.animate-spin')).toBeInTheDocument();
  expect(screen.queryByText(/No reports yet/)).toBeNull();
});

it('shows No reports yet after an empty list loads', () => {
  h.reportsQuery = {
    data: [],
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  };
  const { container } = render(<ReportsPanel />);
  expect(container.querySelector('.animate-spin')).toBeNull();
  expect(screen.getByText('No reports yet. Generate one above.')).toBeInTheDocument();
});
