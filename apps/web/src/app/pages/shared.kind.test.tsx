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

function renderKind(kind: Session['kind']) {
  const session = {
    id: `ses-${kind}`,
    name: 'Acme',
    kind,
    status: 'active',
    targets: [],
    createdAt: '2026-12-01T09:00:00Z',
    severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
  } as unknown as Session;
  render(
    <table>
      <tbody>
        <SessionRow s={session} onOpen={() => undefined} />
      </tbody>
    </table>,
  );
}

it('shows OSINT using kindLabel instead of capitalizing the raw value', () => {
  renderKind('osint');
  const label = screen.getByText('OSINT');
  expect(label).toHaveClass('kind');
  expect(label).not.toHaveStyle({ textTransform: 'capitalize' });
});
