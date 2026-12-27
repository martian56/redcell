import type { ComponentType } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const h = vi.hoisted(() => {
  const answers: Record<string, () => Promise<unknown>> = {};
  const fail = (status: number) => async (): Promise<never> => {
    throw Object.assign(new Error(`${status} on /x`), { status });
  };
  const api = new Proxy({} as Record<string, unknown>, {
    get: (_t, area: string) =>
      new Proxy({}, { get: (_a, method: string) => answers[`${area}.${method}`] ?? fail(503) }),
  });
  return { api, answers, fail };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api, fileDownloadUrl: (id: string) => id }));

import { FindingsPage } from './FindingsPage';
import { KnowledgePage } from './KnowledgePage';
import { NotificationsPage } from './NotificationsPage';
import { OverviewPage } from './OverviewPage';
import { PlaybooksPage } from './PlaybooksPage';
import { ProxiesPage } from './ProxiesPage';
import { ProxyDetailPage } from './ProxyDetailPage';
import { ReportsPage } from './ReportsPage';
import { ServerDetailPage } from './ServerDetailPage';
import { ServersPage } from './ServersPage';
import { SessionsPage } from './SessionsPage';
import { SettingsPage } from './SettingsPage';
import { UpdatesPage } from './UpdatesPage';
import { VpnDetailPage } from './VpnDetailPage';
import { VpnPage } from './VpnPage';

function show(Page: ComponentType, search = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/page/x-1${search}`]}>
        <Routes>
          <Route path="/page/:id" element={<Page />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const session = {
  id: 'ses-1',
  name: 'Acme web',
  client: 'Acme',
  kind: 'network',
  status: 'active',
  targets: [],
  findingsCount: 2,
  severityCounts: { critical: 1, high: 1, medium: 0, low: 0, info: 0 },
  createdAt: '2026-12-01T09:00:00Z',
};

afterEach(() => {
  for (const key of Object.keys(h.answers)) delete h.answers[key];
});

it.each<[string, ComponentType, string, RegExp, string?]>([
  ['Overview', OverviewPage, 'the sessions', /Active sessions/],
  ['Sessions', SessionsPage, 'the sessions', /No sessions match/],
  ['Findings', FindingsPage, 'the sessions', /Loading|No findings match/],
  ['Reports', ReportsPage, 'the sessions', /No reports yet|Nothing to report/],
  ['Servers', ServersPage, 'the servers', /No servers yet/],
  ['Server', ServerDetailPage, 'the server', /not found/],
  ['Proxies', ProxiesPage, 'the proxies', /No proxies yet/],
  ['Proxy', ProxyDetailPage, 'the proxy', /not found/],
  ['VPN', VpnPage, 'the VPN profiles', /No VPN profiles yet/],
  ['VPN profile', VpnDetailPage, 'the VPN profile', /not found/],
  ['Notifications', NotificationsPage, 'the notifications', /No notifications/],
  ['Knowledge', KnowledgePage, 'the knowledge entries', /No entries|No knowledge/],
  ['Engagement history', KnowledgePage, 'the engagement history', /No engagement memories/, '?tab=engagements'],
  ['Playbooks', PlaybooksPage, 'the playbooks', /short technique guides/],
  ['Plugins', PlaybooksPage, 'the plugins', /No plugins yet/, '?tab=plugins'],
  ['Settings', SettingsPage, 'the settings', /Providers & keys/],
  ['Updates', UpdatesPage, 'the update history', /No updates from the console yet/],
])('%s says that the load failed and offers a retry', async (_name, Page, what, emptyText, search) => {
  show(Page, search);
  const message = await screen.findByText(`Could not load ${what}.`);
  expect(message.parentElement).toHaveTextContent('Try again');
  expect(document.body.textContent).not.toMatch(emptyText);
});

it.each<[string, ComponentType, string]>([
  ['servers', ServerDetailPage, 'Server not found.'],
  ['proxies', ProxyDetailPage, 'Proxy not found.'],
  ['vpn', VpnDetailPage, 'VPN profile not found.'],
])('still says not found when the %s item does not exist', async (area, Page, text) => {
  h.answers[`${area}.get`] = h.fail(404);
  show(Page);
  expect(await screen.findByText(text)).toBeInTheDocument();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('keeps the message during a retry and shows the page once it works', async () => {
  show(ServersPage);
  const retry = await screen.findByRole('button', { name: 'Try again' });
  let answer: (v: unknown[]) => void = () => undefined;
  h.answers['servers.list'] = () => new Promise((r) => (answer = r));
  fireEvent.click(retry);
  await waitFor(() => expect(retry).toBeDisabled());
  expect(screen.getByRole('alert')).toBeInTheDocument();
  await act(async () => answer([]));
  expect(await screen.findByText(/No servers yet/)).toBeInTheDocument();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('names the findings and reports when only those fail', async () => {
  h.answers['sessions.list'] = async () => [session];
  const first = show(FindingsPage);
  expect(await screen.findByText('Could not load the findings.')).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/No findings match/);
  first.unmount();
  show(ReportsPage);
  expect(await screen.findByText('Could not load the reports.')).toBeInTheDocument();
  expect(await screen.findByText('Could not load the findings.')).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/No reports yet|Nothing to report/);
});
