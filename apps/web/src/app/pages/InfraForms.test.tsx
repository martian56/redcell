import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { ProxiesPage } from './ProxiesPage';
import { ProxyDetailPage } from './ProxyDetailPage';
import { ServersPage } from './ServersPage';
import { ServerDetailPage } from './ServerDetailPage';

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/servers" element={<ServersPage />} />
          <Route path="/servers/:id" element={<ServerDetailPage />} />
          <Route path="/proxies" element={<ProxiesPage />} />
          <Route path="/proxies/:id" element={<ProxyDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const refused = (detail: string) => Object.assign(new Error('422'), { status: 422, detail });

describe('server and proxy forms', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  it.each([
    ['/servers', /add server/i, 'redcell-ops-3', 'Give the server a name.', 'Enter the hostname or IP address of the server.', 'servers'],
    ['/proxies', /add proxy/i, 'residential-eu-2', 'Give the proxy a label.', 'Enter the URL of the proxy.', 'proxies'],
  ] as const)('%s says which field is missing', async (path, open, first, noName, noAddress, area) => {
    const create = vi.spyOn(h.client[area], 'create');
    renderAt(path);
    fireEvent.click(screen.getByRole('button', { name: open }));
    expect(screen.queryByRole('alert')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(screen.getByRole('alert')).toHaveTextContent(noName);
    fireEvent.change(screen.getByPlaceholderText(first), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(screen.getByRole('alert')).toHaveTextContent(noAddress);
    expect(create).not.toHaveBeenCalled();
  });

  it('keeps the dialog open with the reason when the API refuses a server', async () => {
    vi.spyOn(h.client.servers, 'create').mockRejectedValue(refused('Host must be a hostname or an IP address.'));
    renderAt('/servers');
    fireEvent.click(screen.getByRole('button', { name: /add server/i }));
    fireEvent.change(screen.getByPlaceholderText('redcell-ops-3'), { target: { value: 'x' } });
    fireEvent.change(screen.getByPlaceholderText(/1\.2\.3\.4/), { target: { value: 'bad host' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Host must be a hostname');
    expect(screen.getByDisplayValue('bad host')).toBeInTheDocument();
    expect(h.toast).not.toHaveBeenCalled();
  });

  it.each([
    ['servers', '/servers/srv-1'],
    ['proxies', '/proxies/px-1'],
  ] as const)('shows why an edit in %s was refused', async (area, path) => {
    vi.spyOn(h.client[area], 'update').mockRejectedValue(refused('That value is not valid.'));
    renderAt(path);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('That value is not valid.');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeInTheDocument());
  });
});
