import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient, type Session } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { VpnStatus } from './ConsoleHeader';

async function vpnSession(state?: Session['vpnState']): Promise<Session> {
  const s = await h.client.sessions.create({ name: 'HTB', client: 'HTB', scope: [], targets: ['10.10.10.3'], vpnProfileId: 'vpn-1' });
  const row = (await h.client.sessions.list()).find((x) => x.id === s.id)!;
  return { ...row, vpnState: state };
}

function renderStatus(session: Session, live: boolean) {
  vi.spyOn(h.client.sessions, 'get').mockResolvedValue(session);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <VpnStatus session={session} live={live} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('VpnStatus', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  it('shows the tunnel address and the routes when connected', async () => {
    const session = await vpnSession({
      status: 'connected',
      profileId: 'vpn-1',
      interface: 'rcvpn0',
      tunnelIp: '10.10.14.7',
      routes: ['10.10.10.0/23', '10.129.0.0/16'],
    });
    renderStatus(session, true);
    expect(screen.getByRole('button', { name: 'VPN status: 10.10.14.7' })).toHaveTextContent('VPN 10.10.14.7');
    fireEvent.click(screen.getByRole('button', { name: /^VPN status: / }));
    expect(await screen.findByText('HackTheBox EU')).toBeInTheDocument();
    expect(screen.getByText('rcvpn0')).toBeInTheDocument();
    expect(screen.getByText('10.10.10.0/23, 10.129.0.0/16')).toBeInTheDocument();
  });

  it('shows the failure and reconnects on request while a run is live', async () => {
    const session = await vpnSession({
      status: 'failed',
      profileId: 'vpn-1',
      routes: [],
      error: 'The VPN server rejected the username or password (AUTH_FAILED).',
    });
    const reconnect = vi.spyOn(h.client.vpn, 'reconnect');
    renderStatus(session, true);
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^VPN status: / })).toHaveTextContent('VPN HackTheBox EU failed'),
    );
    fireEvent.click(screen.getByRole('button', { name: /^VPN status: / }));
    expect(screen.getByText(/AUTH_FAILED/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Reconnect' }));
    await waitFor(() => expect(reconnect).toHaveBeenCalledWith(session.id));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Reconnecting the VPN', 'success'));
  });

  it('explains that the tunnel waits for a run when nothing is running', async () => {
    const session = await vpnSession(undefined);
    renderStatus(session, false);
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^VPN status: / })).toHaveTextContent('VPN HackTheBox EU not connected'),
    );
    fireEvent.click(screen.getByRole('button', { name: /^VPN status: / }));
    expect(screen.getByText('The VPN connects when a run starts.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reconnect' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Disconnect' })).toBeDisabled();
  });

  it('ignores a stale state left by a different profile', async () => {
    const session = await vpnSession({ status: 'connected', profileId: 'vpn-2', tunnelIp: '10.66.0.2', routes: [] });
    renderStatus(session, true);
    expect(screen.getByRole('button', { name: /^VPN status: / })).not.toHaveTextContent('10.66.0.2');
    expect(screen.getByRole('button', { name: /^VPN status: / })).toHaveTextContent('not connected');
  });

  it('shows not connected once the run is over even if the last state said connected', async () => {
    const session = await vpnSession({
      status: 'connected',
      profileId: 'vpn-1',
      interface: 'rcwg0',
      tunnelIp: '10.66.0.2',
      routes: ['10.66.0.0/24'],
    });
    renderStatus(session, false);
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /^VPN status: / })).toHaveTextContent('VPN HackTheBox EU not connected'),
    );
    expect(screen.getByRole('button', { name: /^VPN status: / })).not.toHaveTextContent('10.66.0.2');
    expect(screen.getByRole('button', { name: /^VPN status: / }).querySelector('.hd')?.className).toContain('un');
    fireEvent.click(screen.getByRole('button', { name: /^VPN status: / }));
    expect(screen.queryByText('rcwg0')).toBeNull();
  });

  it('keeps showing the tunnel after the run while it is kept for open shells, and disconnects it', async () => {
    const session = await vpnSession({
      status: 'connected',
      profileId: 'vpn-1',
      interface: 'rcwg0',
      tunnelIp: '10.66.0.2',
      routes: [],
      kept: true,
    });
    const disconnect = vi.spyOn(h.client.vpn, 'disconnect');
    renderStatus(session, false);
    expect(screen.getByRole('button', { name: /^VPN status: / })).toHaveTextContent('VPN 10.66.0.2');
    fireEvent.click(screen.getByRole('button', { name: /^VPN status: / }));
    expect(screen.getByText(/Kept up after the run/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reconnect' })).not.toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => expect(disconnect).toHaveBeenCalledWith(session.id));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Disconnecting the VPN', 'success'));
  });
});
