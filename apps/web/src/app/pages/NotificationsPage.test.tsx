import type { ReactNode } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient, type Notification } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client, fileDownloadUrl: () => '#' }));

import { NotificationsPage } from './NotificationsPage';
import { ReportsPage } from './ReportsPage';

const Where = () => {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{pathname + search}</div>;
};
const where = () => screen.getByTestId('where').textContent;

function show(page: ReactNode, url: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        {page}
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function choose(filter: RegExp, option: string) {
  const chip = screen.getByRole('button', { name: filter });
  fireEvent.click(chip);
  fireEvent.click(within(chip.parentElement!).getByText(option, { selector: '.menu *' }));
}

beforeEach(() => {
  h.client = createMockClient();
});

it('filters by unread and kind and keeps both in the URL', async () => {
  show(<NotificationsPage />, '/notifications');
  expect(await screen.findByText('Report ready')).toBeInTheDocument();
  choose(/^Show:/, 'Unread');
  await waitFor(() => expect(screen.queryByText('Report ready')).toBeNull());
  expect(screen.getByText('Critical finding')).toBeInTheDocument();
  choose(/^Kind:/, 'Runs');
  await waitFor(() => expect(screen.queryByText('Critical finding')).toBeNull());
  expect(screen.getByText('Run failed')).toBeInTheDocument();
  expect(where()).toBe('/notifications?show=unread&kind=runs');
});

it('loads more than the first fifty', async () => {
  const items = Array.from({ length: 70 }, (_, i): Notification => ({
    id: `n-${i}`, kind: 'infra', title: `Note ${i}`, read: false, createdAt: '2026-12-01T09:00:00Z',
  }));
  vi.spyOn(h.client.notifications, 'list').mockImplementation(async (p) => ({ items: items.slice(0, p?.limit), unread: 70 }));
  show(<NotificationsPage />, '/notifications');
  expect(await screen.findByText('Note 49')).toBeInTheDocument();
  expect(screen.queryByText('Note 50')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Show more' }));
  expect(await screen.findByText('Note 69')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull();
});

it('opens what a notification is about and marks it as read', async () => {
  show(<NotificationsPage />, '/notifications');
  fireEvent.click(await screen.findByText('Critical finding'));
  expect(where()).toBe('/findings?session=ses-acme');
  await waitFor(() => expect(screen.getByText('Critical finding').closest('button')).not.toHaveClass('unread'));
});

it('points out the report a notification links to', async () => {
  const report = { id: 'rep-9', sessionId: 'ses-acme', title: 'Final report', status: 'ready', formats: [], artifacts: {}, createdAt: '2026-12-01T09:00:00Z' };
  vi.spyOn(h.client.reports, 'list').mockResolvedValue([report, { ...report, id: 'rep-8', title: 'Draft report' }] as never);
  show(<ReportsPage />, '/reports?session=ses-acme&report=rep-9');
  expect((await screen.findByText('Final report')).closest('tr')).toHaveAttribute('aria-current', 'true');
  expect(screen.getByText('Draft report').closest('tr')).not.toHaveAttribute('aria-current');
});

it('loads a linked report that the cached list does not have yet', async () => {
  const old = { id: 'rep-8', sessionId: 'ses-acme', title: 'Draft report', status: 'ready', formats: [], artifacts: {}, createdAt: '2026-12-01T09:00:00Z' };
  const list = vi.spyOn(h.client.reports, 'list')
    .mockResolvedValueOnce([old] as never)
    .mockResolvedValue([old, { ...old, id: 'rep-9', title: 'Final report' }] as never);
  show(<ReportsPage />, '/reports?session=ses-acme&report=rep-9');
  expect((await screen.findByText('Final report')).closest('tr')).toHaveAttribute('aria-current', 'true');
  expect(list).toHaveBeenCalledTimes(2);
});

it('looks only once for a report that does not exist', async () => {
  const list = vi.spyOn(h.client.reports, 'list').mockImplementation(async () => []);
  show(<ReportsPage />, '/reports?session=ses-acme&report=rep-gone');
  await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
  await new Promise((r) => setTimeout(r, 100));
  expect(list).toHaveBeenCalledTimes(2);
});
