import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const h = vi.hoisted(() => {
  const session = (id: string, status: string, runStatus: string | null) => ({
    id, name: id, client: '', kind: 'network', status, runStatus, scope: [], targets: [],
    createdAt: '2026-12-01T09:00:00Z', findingsCount: 0,
    severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 }, servers: [],
  });
  const initial = [
    session('one', 'active', 'running'),
    session('two', 'active', 'paused'),
    session('three', 'active', 'completed'),
    session('four', 'active', null),
    session('five', 'planning', null),
    session('six', 'archived', 'running'),
    session('seven', 'archived', 'completed'),
  ];
  return {
    initial,
    sessions: initial as typeof initial | undefined,
  };
});

vi.mock('@/features/hooks', () => ({
  useSessions: () => ({ data: h.sessions }),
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

it('shows an empty message when sessions have loaded and the list is empty', () => {
  h.sessions = [];
  try {
    render(
      <MemoryRouter>
        <OverviewPage />
      </MemoryRouter>,
    );
    const cell = screen.getByText('No sessions yet. Start one with New session.').closest('td');
    expect(cell).toHaveAttribute('colspan', '8');
  } finally {
    h.sessions = h.initial;
  }
});

it('does not show the empty message before sessions have loaded', () => {
  h.sessions = undefined;
  try {
    render(
      <MemoryRouter>
        <OverviewPage />
      </MemoryRouter>,
    );
    expect(screen.queryByText('No sessions yet. Start one with New session.')).toBeNull();
  } finally {
    h.sessions = h.initial;
  }
});
