import { expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('@/features/hooks', () => ({
  useSessions: () => ({
    data: [
      {
        id: 'ses-1', name: 'Acme web', kind: 'network', status: 'active', targets: [], findingsCount: 0,
        severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 }, createdAt: '2026-12-01T09:00:00Z',
      },
    ],
  }),
  useSetupStatus: () => ({ data: { hasAiKey: false, hasNgrok: false, dismissed: [] } }),
  useDismissSetupAction: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/components/ui/AreaChart', () => ({ AreaChart: () => null }));

import { OverviewPage } from './OverviewPage';

const Where = () => {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{pathname + search}</div>;
};

function show() {
  render(
    <MemoryRouter initialEntries={['/overview']}>
      <OverviewPage />
      <Where />
    </MemoryRouter>,
  );
}

it.each([
  ['Add a key', '/settings'],
  ['Add ngrok token', '/settings?tab=integrations'],
])('opens the right settings tab from "%s"', (button, url) => {
  show();
  fireEvent.click(screen.getByRole('button', { name: button }));
  expect(screen.getByTestId('where').textContent).toBe(url);
});

it('has a header for every column of the sessions table', () => {
  show();
  const cells = screen.getByText('Acme web').closest('tr')!.children;
  expect(screen.getAllByRole('columnheader')).toHaveLength(cells.length);
});
