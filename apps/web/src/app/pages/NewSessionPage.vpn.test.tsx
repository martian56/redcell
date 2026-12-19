import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { NewSessionPage } from './NewSessionPage';

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <NewSessionPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const trigger = (label: string) => screen.getByText(label).closest('button') as HTMLButtonElement;

async function pick(current: string, option: string) {
  fireEvent.click(trigger(current));
  fireEvent.click(await screen.findByRole('button', { name: option }));
}

describe('NewSessionPage egress pickers', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
  });

  it('choosing a VPN clears and disables the proxy, and the reverse', async () => {
    renderPage();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('Direct (no proxy)', 'residential-eu-1');
    expect(trigger('No VPN')).toBeDisabled();
    expect(screen.getByText(/so the VPN is off/)).toBeInTheDocument();

    await pick('residential-eu-1', 'Direct (no proxy)');
    expect(trigger('No VPN')).not.toBeDisabled();

    await pick('No VPN', 'HackTheBox EU');
    expect(trigger('Direct (no proxy)')).toBeDisabled();
    expect(screen.getByText(/so the egress proxy is off/)).toBeInTheDocument();
  });

  it('sends the VPN with the new session and never a proxy next to it', async () => {
    renderPage();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    const create = vi.spyOn(h.client.sessions, 'create');
    fireEvent.change(screen.getByPlaceholderText('ACME External Q3'), { target: { value: 'HTB Lame' } });
    fireEvent.change(screen.getByPlaceholderText('https://app.example.com'), { target: { value: '10.10.10.3' } });
    await pick('No VPN', 'HackTheBox EU');
    fireEvent.click(screen.getByRole('button', { name: 'Create session' }));
    await waitFor(() => expect(create).toHaveBeenCalled());
    const input = create.mock.calls[0]![0];
    expect(input.vpnProfileId).toBe('vpn-1');
    expect(input.proxyId).toBeUndefined();
  });

  it('warns when the chosen server cannot run a VPN', async () => {
    const servers = await h.client.servers.list();
    vi.spyOn(h.client.servers, 'list').mockResolvedValue([
      { ...servers[0]!, vpnReady: false },
      { ...servers[1]!, vpnReady: undefined },
    ]);
    renderPage();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    await pick('Local (this host)', servers[0]!.name);
    expect(screen.getByText(`${servers[0]!.name} has no tun device, so the VPN cannot start there.`)).toBeInTheDocument();
    await pick(servers[0]!.name, servers[1]!.name);
    expect(screen.getByText(`Test ${servers[1]!.name} on the Servers page to check that it can run a VPN.`)).toBeInTheDocument();
  });

  it('turns the VPN off for mobile sessions', async () => {
    renderPage();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    fireEvent.click(screen.getByRole('button', { name: 'Mobile' }));
    expect(trigger('No VPN')).toBeDisabled();
    expect(screen.getByText('A VPN is not available for mobile sessions.')).toBeInTheDocument();
  });
});

describe('NewSessionPage host VPN note', () => {
  beforeEach(() => {
    h.client = createMockClient();
    Element.prototype.scrollTo = vi.fn() as unknown as typeof Element.prototype.scrollTo;
  });

  const caps = (dockerReachable: boolean, available: boolean, reason: string) => ({
    host: { dockerReachable, os: '', osType: 'linux', kernel: '', arch: '', cpus: 1, ramGb: 1 },
    features: { vpn_client: { available, reason } },
  });

  it('says nothing about the host when the probe could not reach Docker', async () => {
    vi.spyOn(h.client.system, 'capabilities').mockResolvedValue(
      caps(false, false, 'Docker is not reachable, so no session container can run a VPN client'),
    );
    renderPage();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText(/This host cannot run the VPN/)).toBeNull();
  });

  it('warns when Docker is reachable but cannot give containers a tun device', async () => {
    vi.spyOn(h.client.system, 'capabilities').mockResolvedValue(
      caps(true, false, 'rootless Docker cannot hand session containers NET_ADMIN and /dev/net/tun'),
    );
    renderPage();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    expect(await screen.findByText(/This host cannot run the VPN: rootless Docker/)).toBeInTheDocument();
  });
});
