import type { ReactNode } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { PageShell } from './PageShell';
import { ProxyDetailPage } from './ProxyDetailPage';
import { ServerDetailPage } from './ServerDetailPage';

const Where = () => <div data-testid="where">{useLocation().pathname}</div>;

function show(path: string, route: string, page: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={page} />
          <Route path="*" element={null} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
});

it('shows the back link, test and delete buttons of a server', async () => {
  const [server] = await h.client.servers.list();
  const test = vi.spyOn(h.client.servers, 'test');
  show(`/servers/${server!.id}`, '/servers/:id', <ServerDetailPage />);
  expect(await screen.findByRole('button', { name: 'Delete' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
  await waitFor(() => expect(test).toHaveBeenCalled());
  fireEvent.click(screen.getByRole('button', { name: 'Servers' }));
  expect(screen.getByTestId('where')).toHaveTextContent(/^\/servers$/);
});

it('shows the back link, test and delete buttons of a proxy', async () => {
  const [proxy] = await h.client.proxies.list();
  show(`/proxies/${proxy!.id}`, '/proxies/:id', <ProxyDetailPage />);
  expect(await screen.findByRole('button', { name: 'Delete' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Test proxy' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Proxies' }));
  expect(screen.getByTestId('where')).toHaveTextContent(/^\/proxies$/);
});

it('leaves no empty bar on a page without actions', () => {
  render(<PageShell title="Lab"><p>Body</p></PageShell>);
  expect(screen.getByText('Body').previousSibling).toBeNull();
});
