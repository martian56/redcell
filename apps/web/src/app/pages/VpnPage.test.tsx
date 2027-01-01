import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { VpnPage } from './VpnPage';
import { VpnDetailPage } from './VpnDetailPage';

const WG = `[Interface]
PrivateKey = BwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwc=
Address = 10.66.0.2/32

[Peer]
PublicKey = CAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAg=
AllowedIPs = 10.66.0.0/24
Endpoint = 198.51.100.9:51820
`;

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/vpn" element={<VpnPage />} />
          <Route path="/vpn/:id" element={<VpnDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('age of the last VPN test', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    h.client = createMockClient();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it.each(['/vpn', '/vpn/vpn-1'])('keeps counting while %s stays open', async (path) => {
    renderAt(path);
    expect(await screen.findByText('Last test passed, 30m ago')).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(120_000));
    expect(screen.getByText('Last test passed, 32m ago')).toBeInTheDocument();
  });
});

const rowFor = (name: string) => screen.getByText(name, { selector: '.nn' }).closest('tr') as HTMLElement;

describe('VpnPage', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  it('lists profiles with type, endpoint, status and tunnel address', async () => {
    renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    const htb = rowFor('HackTheBox EU');
    expect(within(htb).getByText('edge-eu-free-1.hackthebox.eu:1337')).toBeInTheDocument();
    expect(within(htb).getByText('OpenVPN')).toBeInTheDocument();
    expect(within(htb).getByText('Last test passed, 30m ago')).toBeInTheDocument();
    expect(within(htb).queryByText('Connected')).toBeNull();
    expect(within(htb).queryByText('10.10.14.7')).toBeNull();
    const wg = rowFor('Lab WireGuard');
    expect(within(wg).getByText('WireGuard')).toBeInTheDocument();
    expect(within(wg).getByText('Not tested')).toBeInTheDocument();
  });

  it('shows Connected with the session name only while a session holds the tunnel', async () => {
    const session = await h.client.sessions.create({
      name: 'Lab box',
      client: 'Lab',
      scope: [],
      targets: ['10.129.0.5'],
      vpnProfileId: 'vpn-1',
    });
    await h.client.vpn.reconnect(session.id);
    const { unmount } = renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    expect(within(rowFor('HackTheBox EU')).getByText('Connected')).toBeInTheDocument();
    expect(within(rowFor('HackTheBox EU')).getByText('Lab box')).toBeInTheDocument();
    expect(within(rowFor('HackTheBox EU')).getByText('10.10.14.7')).toBeInTheDocument();
    unmount();

    await h.client.vpn.disconnect(session.id);
    renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    expect(within(rowFor('HackTheBox EU')).getByText('Last test passed, 30m ago')).toBeInTheDocument();
    expect(within(rowFor('HackTheBox EU')).queryByText('Lab box')).toBeNull();
  });

  it('adds a WireGuard profile from pasted text and switches the type on its own', async () => {
    renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    fireEvent.click(screen.getByRole('button', { name: /add vpn/i }));
    fireEvent.change(screen.getByPlaceholderText('HackTheBox EU'), { target: { value: 'Office lab' } });
    expect(screen.getByText('Username')).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText(/paste the \.ovpn/i), { target: { value: WG } });
    expect(screen.getByRole('button', { name: 'WireGuard' }).className).toContain('bg-accent');
    expect(screen.queryByText('Username')).toBeNull();
    const create = vi.spyOn(h.client.vpn, 'create');
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await screen.findByText('Office lab', { selector: '.nn' });
    expect(create).toHaveBeenCalledWith({ name: 'Office lab', kind: 'wireguard', config: WG, username: undefined, password: undefined });
    expect(h.toast).toHaveBeenCalledWith('VPN profile added', 'success');
    expect(within(rowFor('Office lab')).getByText('198.51.100.9:51820')).toBeInTheDocument();
  });

  it('shows the server reason when a config is refused', async () => {
    renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    fireEvent.click(screen.getByRole('button', { name: /add vpn/i }));
    fireEvent.change(screen.getByPlaceholderText('HackTheBox EU'), { target: { value: 'THM' } });
    fireEvent.change(screen.getByPlaceholderText(/paste the \.ovpn/i), {
      target: { value: 'client\nremote 10.0.0.1 1194\nauth-user-pass\n' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() =>
      expect(h.toast).toHaveBeenCalledWith('This config asks for a username and password. Add them with the profile.', 'error'),
    );
    expect(screen.getByText('Username')).toBeInTheDocument();
  });

  it('loads a config from an uploaded file and names the profile after it', async () => {
    renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    fireEvent.click(screen.getByRole('button', { name: /add vpn/i }));
    const file = new File([WG], 'lab-wg0.conf', { type: 'text/plain' });
    fireEvent.change(screen.getByLabelText('VPN config file'), { target: { files: [file] } });
    await waitFor(() => expect((screen.getByPlaceholderText('HackTheBox EU') as HTMLInputElement).value).toBe('lab-wg0'));
    expect((screen.getByPlaceholderText(/paste the \.ovpn/i) as HTMLTextAreaElement).value).toBe(WG);
  });

  it('tests a profile from the list', async () => {
    renderAt('/vpn');
    await screen.findByText('Lab WireGuard', { selector: '.nn' });
    fireEvent.click(within(rowFor('Lab WireGuard')).getByRole('button', { name: 'Test' }));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Connected (tunnel address 10.66.0.2)', 'success'));
    await waitFor(() => expect(within(rowFor('Lab WireGuard')).getByText(/^Last test passed, /)).toBeInTheDocument());
  });
});

describe('VpnDetailPage', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  it('shows the redacted summary and runs a connection test', async () => {
    renderAt('/vpn/vpn-1');
    await screen.findByText('Connection');
    expect(screen.getByText('ca, cert, key, tls-auth')).toBeInTheDocument();
    expect(screen.getByText('UDP')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(await screen.findByText(/tunnel address 10\.10\.14\.7/)).toBeInTheDocument();
  });

  it('tells a saved test result from a live tunnel', async () => {
    const { unmount } = renderAt('/vpn/vpn-1');
    expect(await screen.findByText('Last test passed, 30m ago')).toBeInTheDocument();
    unmount();

    const session = await h.client.sessions.create({
      name: 'Lab box',
      client: 'Lab',
      scope: [],
      targets: ['10.129.0.5'],
      vpnProfileId: 'vpn-1',
    });
    await h.client.vpn.reconnect(session.id);
    renderAt('/vpn/vpn-1');
    expect(await screen.findByText('Connected in Lab box')).toBeInTheDocument();
  });

  it('keeps showing the live tunnel address and routes when the saved ones are cleared', async () => {
    const session = await h.client.sessions.create({
      name: 'Lab box',
      client: 'Lab',
      scope: [],
      targets: ['10.129.0.5'],
      vpnProfileId: 'vpn-1',
    });
    await h.client.vpn.reconnect(session.id);
    const saved = await h.client.vpn.update('vpn-1', { password: 'changed' });
    expect(saved.tunnelIp).toBeUndefined();
    expect(saved.routes).toEqual([]);
    renderAt('/vpn/vpn-1');
    expect(await screen.findByText('Connected in Lab box')).toBeInTheDocument();
    expect(screen.getByText('10.10.14.7')).toBeInTheDocument();
    expect(screen.getByText('10.10.10.0/23, 10.129.0.0/16')).toBeInTheDocument();
  });

  it('shows the saved routes, not those of an older test, once the profile is refreshed', async () => {
    renderAt('/vpn/vpn-1');
    fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }));
    expect(await screen.findByText(/tunnel address 10\.10\.14\.7/)).toBeInTheDocument();
    expect(screen.getByText('10.10.10.0/23, 10.129.0.0/16')).toBeInTheDocument();
    await h.client.vpn.update('vpn-1', { password: 'changed' });
    window.dispatchEvent(new Event('visibilitychange'));
    await waitFor(() => expect(screen.queryByText('10.10.10.0/23, 10.129.0.0/16')).toBeNull());
  });

  it('lists what was removed from the uploaded file', async () => {
    renderAt('/vpn/vpn-2');
    expect(await screen.findByText("Removed 'PostUp': commands never run.")).toBeInTheDocument();
  });

  it('refuses to delete a profile a session still uses', async () => {
    await h.client.sessions.create({ name: 'Lab box', client: 'Lab', scope: [], targets: ['10.66.0.5'], vpnProfileId: 'vpn-2' });
    renderAt('/vpn/vpn-2');
    await screen.findByText('Connection');
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() =>
      expect(h.toast).toHaveBeenCalledWith('1 session uses this VPN profile. Pick another VPN for them first.', 'error'),
    );
  });

  it('renames a profile', async () => {
    renderAt('/vpn/vpn-2');
    await screen.findByText('Configuration');
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    const name = screen.getByDisplayValue('Lab WireGuard');
    fireEvent.change(name, { target: { value: 'Lab WG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('VPN profile updated', 'success'));
    expect((await h.client.vpn.get('vpn-2')).name).toBe('Lab WG');
  });

  it('uses a focusable button to trigger VPN config file upload', async () => {
    const first = renderAt('/vpn');
    await screen.findByText('HackTheBox EU', { selector: '.nn' });
    fireEvent.click(screen.getByRole('button', { name: /add vpn/i }));
    const addBtn = screen.getByRole('button', { name: 'Upload file' });
    const addInput = screen.getByLabelText('VPN config file') as HTMLInputElement;
    const addClick = vi.spyOn(addInput, 'click');
    fireEvent.click(addBtn);
    expect(addClick).toHaveBeenCalledTimes(1);
    first.unmount();

    renderAt('/vpn/vpn-2');
    await screen.findByText('Configuration');
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    const editBtn = screen.getByRole('button', { name: 'Upload file' });
    const editInput = screen.getByLabelText('VPN config file') as HTMLInputElement;
    const editClick = vi.spyOn(editInput, 'click');
    fireEvent.click(editBtn);
    expect(editClick).toHaveBeenCalledTimes(1);
  });
});
