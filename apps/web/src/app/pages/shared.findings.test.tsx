import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { Session } from '@redcell/api-client';

vi.mock('@/features/hooks', () => ({
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/features/ModelFacts', () => ({ ModelFactsLine: () => null }));

import { SessionRow } from './shared';

function renderRow(counts: Partial<Session['severityCounts']>) {
  const session = {
    id: 'ses-1', name: 'Acme web', kind: 'network', status: 'active', targets: [],
    createdAt: '2026-12-01T09:00:00Z', severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0, ...counts },
  } as unknown as Session;
  render(
    <table>
      <tbody>
        <SessionRow s={session} onOpen={() => undefined} />
      </tbody>
    </table>,
  );
}

it('says how many findings of each severity a session has', () => {
  renderRow({ critical: 2, high: 5 });
  expect(screen.getByRole('img', { name: '2 critical, 5 high' })).toHaveAttribute('data-tip', '2 critical, 5 high');
});

it('shows a bar for info-only findings instead of the empty dot', () => {
  renderRow({ info: 3 });
  const bar = screen.getByRole('img', { name: '3 info' });
  expect(bar).toHaveAttribute('data-tip', '3 info');
  expect(bar.querySelector('i')?.style.background).toBe('var(--color-info)');
  expect(screen.queryByText('·')).toBeNull();
});

it('has no bars without findings', () => {
  renderRow({});
  expect(screen.queryByRole('img')).toBeNull();
  expect(screen.getByText('·')).toBeInTheDocument();
});
