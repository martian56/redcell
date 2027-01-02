import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

  it.each([
    ['servers', '/servers/srv-1', 'Region', { region: 'x' }],
    ['proxies', '/proxies/px-1', 'Label', { label: 'x' }],
  ] as const)('sends only the changed fields of an edit in %s', async (area, path, label, input) => {
    const update = vi.spyOn(h.client[area], 'update');
    renderAt(path);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText(label), { target: { value: ' x ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith(path.split('/')[2], input));
  });

  it.each([
    ['/servers', /add server/i, 'Auth method', 'Password'],
    ['/servers/srv-1', 'Edit', 'Replace credential (optional)', 'Password'],
    ['/proxies', /add proxy/i, 'Auth', 'Credentials'],
    ['/proxies/px-1', 'Edit', 'Auth', 'Credentials'],
  ] as const)('%s (%s) keeps the choice when the label "%s" is clicked', async (path, open, label, choice) => {
    renderAt(path);
    fireEvent.click(await screen.findByRole('button', { name: open }));
    fireEvent.click(screen.getByRole('button', { name: choice }));
    const password = () => screen.getByLabelText(/^(new )?password/i);
    expect(password()).toBeInTheDocument();
    fireEvent.click(screen.getAllByText(label).at(-1)!);
    expect(password()).toBeInTheDocument();
  });

  const forms = [
    ['servers', '/servers', 'create', /add server/i, 'Add'],
    ['proxies', '/proxies', 'create', /add proxy/i, 'Add'],
    ['servers', '/servers/srv-1', 'update', 'Edit', 'Save'],
    ['proxies', '/proxies/px-1', 'update', 'Edit', 'Save'],
  ] as const;

  async function cancelWhilePending(
    area: 'servers' | 'proxies',
    path: string,
    method: 'create' | 'update',
    open: string | RegExp,
    send: string,
  ) {
    let settle = { resolve: (_: unknown) => {}, reject: (_: unknown) => {} };
    const pending = new Promise((resolve, reject) => {
      settle = { resolve, reject };
    });
    vi.spyOn(h.client[area] as unknown as Record<string, () => Promise<unknown>>, method).mockReturnValue(pending);
    renderAt(path);
    fireEvent.click(await screen.findByRole('button', { name: open }));
    if (method === 'create') {
      for (const box of screen.getAllByRole('textbox').slice(0, 2)) {
        fireEvent.change(box, { target: { value: 'x' } });
      }
    }
    fireEvent.click(screen.getByRole('button', { name: send }));
    await waitFor(() => expect(screen.getByRole('button', { name: send })).toBeDisabled());
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    return {
      ...settle,
      reopen: () => fireEvent.click(screen.getByRole('button', { name: open })),
      idle: () => waitFor(() => expect(screen.getByRole('button', { name: send })).toBeEnabled()),
    };
  }

  async function reopenWhilePending(...form: Parameters<typeof cancelWhilePending>) {
    const pending = await cancelWhilePending(...form);
    pending.reopen();
    return pending;
  }

  it.each(forms)('%s at %s: a %s failure after Cancel is a toast', async (...form) => {
    const { reject } = await cancelWhilePending(...form);
    reject(refused('That value is not valid.'));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('That value is not valid.', 'error'));
    expect(h.toast.mock.calls.filter(([, tone]) => tone === 'error')).toHaveLength(1);
  });

  it.each(forms.filter(([, , method]) => method === 'create'))(
    '%s at %s: a %s that finishes after Cancel leaves an empty form',
    async (...form) => {
      const { resolve, reopen } = await cancelWhilePending(...form);
      resolve({});
      await waitFor(() => expect(h.toast).toHaveBeenCalled());
      reopen();
      expect(screen.getAllByRole('textbox')[0]).toHaveValue('');
    },
  );

  it.each(forms)('%s at %s: a late %s failure is a toast, not an error in the reopened form', async (...form) => {
    const { reject, idle } = await reopenWhilePending(...form);
    reject(refused('That value is not valid.'));
    await idle();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(h.toast).toHaveBeenCalledWith('That value is not valid.', 'error');
  });

  it.each(forms)('%s at %s: a late %s success leaves the reopened form open', async (...form) => {
    const { resolve, idle } = await reopenWhilePending(...form);
    resolve({});
    await waitFor(() => expect(h.toast).toHaveBeenCalled());
    await idle();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
  });

  it('marks the selected Segmented choice button with aria-pressed', () => {
    renderAt('/proxies');
    fireEvent.click(screen.getByRole('button', { name: /add proxy/i }));
    const dialog = within(screen.getByRole('dialog'));
    const http = dialog.getByRole('button', { name: 'HTTP' });
    const https = dialog.getByRole('button', { name: 'HTTPS' });
    const socks5 = dialog.getByRole('button', { name: 'SOCKS5' });
    expect(http).toHaveAttribute('aria-pressed', 'true');
    expect(https).toHaveAttribute('aria-pressed', 'false');
    expect(socks5).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(socks5);
    expect(http).toHaveAttribute('aria-pressed', 'false');
    expect(https).toHaveAttribute('aria-pressed', 'false');
    expect(socks5).toHaveAttribute('aria-pressed', 'true');
  });
});
