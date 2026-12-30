import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { Session } from '@redcell/api-client';

const h = vi.hoisted(() => ({ sessions: [] as unknown[] }));

vi.mock('@/features/hooks', () => ({
  useSessions: () => ({ data: h.sessions, isLoading: false }),
  useSetupStatus: () => ({ data: undefined }),
  useDismissSetupAction: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/features/ModelFacts', () => ({ ModelFactsLine: () => null }));

import { OverviewPage } from './OverviewPage';
import { SessionsPage } from './SessionsPage';

const ago = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

const session = (id: string, createdDays: number, activeDays?: number) =>
  ({
    id,
    name: id,
    client: '',
    kind: 'network',
    status: 'active',
    scope: [],
    targets: [],
    createdAt: ago(createdDays),
    lastActiveAt: activeDays === undefined ? undefined : ago(activeDays),
    findingsCount: 0,
    severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    servers: [],
  }) as unknown as Session;

describe.each([
  ['Overview', OverviewPage],
  ['Sessions', SessionsPage],
])('last active on %s', (_name, Page) => {
  beforeEach(() => {
    h.sessions = [session('new-idle', 3), session('old-busy', 30, 1), session('old-idle', 40, 20)];
  });

  it('shows and sorts by the latest activity, not the creation date', () => {
    render(
      <MemoryRouter>
        <Page />
      </MemoryRouter>,
    );
    const rows = ['old-busy', 'new-idle', 'old-idle'].map(
      (n) => screen.getByText(n, { selector: '.nn' }).closest('tr') as HTMLTableRowElement,
    );
    expect(rows.map((r) => r.rowIndex)).toEqual([1, 2, 3]);
    expect(rows[0]!.querySelector('[data-label="Last active"]')).toHaveTextContent('1d ago');
  });
});
