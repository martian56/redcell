import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const h = vi.hoisted(() => {
  const session = (id: string, status: string, runStatus: string | null) => ({
    id, name: id, client: '', kind: 'network', status, runStatus, scope: [], targets: [],
    createdAt: '2026-12-01T09:00:00Z', findingsCount: 0,
    severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 }, servers: [],
  });
  const sessions = [
      session('one', 'active', 'running'),
      session('two', 'active', 'paused'),
      session('three', 'active', 'completed'),
      session('four', 'active', null),
      session('five', 'planning', null),
      session('six', 'archived', 'running'),
      session('seven', 'archived', 'completed'),
  ];
  return {
    sessions: sessions as typeof sessions | undefined,
    isLoading: false,
  };
});

vi.mock('@/features/hooks', () => ({
  useSessions: () => ({ data: h.sessions, isLoading: h.isLoading }),
  useSetupStatus: () => ({ data: undefined }),
  useDismissSetupAction: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/features/ModelFacts', () => ({ ModelFactsLine: () => null }));

import { OverviewPage } from './OverviewPage';

it('counts only sessions with a live run as active', () => {
  render(
    <MemoryRouter>
      <OverviewPage />
    </MemoryRouter>,
  );
  const card = screen.getByText('Active sessions').closest('.kpi') as HTMLElement;
  expect(card.querySelector('.v')).toHaveTextContent('3');
  expect(card).toHaveTextContent('7 total');
  expect(screen.getByText('1 archived')).toBeInTheDocument();
  expect(screen.getByText('Idle · completed')).toBeInTheDocument();
  expect(screen.getByText('Paused')).toBeInTheDocument();
});

it('shows dashes instead of 0 while sessions are loading', () => {
  const prevSessions = h.sessions;
  h.sessions = undefined;
  h.isLoading = true;
  try {
    const { container } = render(
      <MemoryRouter>
        <OverviewPage />
      </MemoryRouter>,
    );
    const values = [...container.querySelectorAll('.kpi .v')].map((el) => el.textContent);
    expect(values).toEqual(['-', '-', '-', '-']);
    expect(screen.queryByText(/0 total/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/0 archived/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/0 open/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/needs triage/i)).not.toBeInTheDocument();
    for (const el of container.querySelectorAll('.kpi, .card')) {
      expect(el.textContent).not.toMatch(/\b0\b/);
    }
  } finally {
    h.sessions = prevSessions;
    h.isLoading = false;
  }
});
