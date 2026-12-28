import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  toast: vi.fn(),
  ui: { activeSessionId: 'ses-initech' as string | null, activeRunId: null as string | null, setActiveRun: vi.fn() },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));
vi.mock('@/store/ui', () => ({ useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui) }));

import { SessionSettingsPanel } from './SessionSettingsPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SessionSettingsPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const trigger = (label: string) => screen.getByText(label).closest('button') as HTMLButtonElement;

async function pick(current: string, option: string) {
  fireEvent.click(trigger(current));
  fireEvent.click(await screen.findByRole('button', { name: option }));
}

beforeEach(() => {
  configure({ asyncUtilTimeout: 4000 });
  h.client = createMockClient();
  h.toast.mockReset();
  h.ui.activeSessionId = 'ses-initech';
});

describe('Session settings egress', () => {
  it('choosing a VPN clears and disables the proxy, and the reverse', async () => {
    renderPanel();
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

  it('saves only what changed and never a proxy next to the VPN', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    fireEvent.change(screen.getByPlaceholderText('ACME Corp'), { target: { value: 'Initech Ltd' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('ses-initech', { vpnProfileId: 'vpn-1', client: 'Initech Ltd' }),
    );
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Settings saved', 'success'));
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('warns when the chosen server cannot run a VPN', async () => {
    const servers = await h.client.servers.list();
    vi.spyOn(h.client.servers, 'list').mockResolvedValue([
      { ...servers[0]!, vpnReady: false },
      { ...servers[1]!, vpnReady: undefined },
    ]);
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    await pick('Local (this host)', servers[0]!.name);
    expect(screen.getByText(`${servers[0]!.name} has no tun device, so the VPN cannot start there.`)).toBeInTheDocument();
    await pick(servers[0]!.name, servers[1]!.name);
    expect(screen.getByText(`Test ${servers[1]!.name} on the Servers page to check that it can run a VPN.`)).toBeInTheDocument();
  });

  it('turns the VPN off for mobile sessions', async () => {
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    fireEvent.click(screen.getByRole('button', { name: 'Mobile' }));
    expect(trigger('No VPN')).toBeDisabled();
    expect(screen.getByText('A VPN is not available for mobile sessions.')).toBeInTheDocument();
  });
});

describe('Session settings save paths', () => {
  it('says which changes wait for the next run once runs exist', async () => {
    renderPanel();
    expect(await screen.findByText(/Changes apply to the next run/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Start run' })).toBeNull();
  });

  it('saves and starts a planning session, and shows why a start is refused', async () => {
    h.ui.activeSessionId = 'ses-new';
    const draft = await h.client.sessions.createDraft({});
    h.ui.activeSessionId = draft.id;
    const start = vi.spyOn(h.client.sessions, 'start');
    renderPanel();
    const startBtn = await screen.findByRole('button', { name: 'Start run' });
    expect(screen.queryByText(/Changes apply to the next run/)).toBeNull();
    fireEvent.click(startBtn);
    await waitFor(() => expect(start).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith(expect.stringMatching(/scope/), 'error'));

    fireEvent.click(screen.getByRole('button', { name: 'Network' }));
    fireEvent.change(screen.getByPlaceholderText(/example\.com 10\.0\.0\.0/), { target: { value: 'app.acme.com' } });
    fireEvent.change(screen.getByPlaceholderText('https://app.example.com'), { target: { value: 'https://app.acme.com' } });
    const update = vi.spyOn(h.client.sessions, 'update');
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(start).toHaveBeenCalledTimes(2));
    expect(update).toHaveBeenCalledWith(draft.id, {
      kind: 'network',
      scope: ['app.acme.com'],
      targets: ['https://app.acme.com'],
    });
    await waitFor(async () => expect((await h.client.sessions.get(draft.id)).status).toBe('active'));
    await waitFor(() => expect(h.ui.setActiveRun).toHaveBeenCalled());
  });

  it('shows the reason when a change is refused', async () => {
    vi.spyOn(h.client.sessions, 'update').mockRejectedValue(
      Object.assign(new Error('422'), { status: 422, detail: 'There is no proxy with id px-9.' }),
    );
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    fireEvent.change(screen.getByPlaceholderText('ACME Corp'), { target: { value: 'X' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('There is no proxy with id px-9.');
  });

  it('adds and removes assessment files', async () => {
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    const file = new File(['apk'], 'app.apk', { type: 'application/vnd.android.package-archive' });
    fireEvent.change(screen.getByLabelText('Add assessment files'), { target: { files: [file] } });
    expect(await screen.findByText('app.apk')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(screen.queryByText('app.apk')).toBeNull());
  });
});

describe('Session settings model picker', () => {
  it('searches the models and saves the pick', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    fireEvent.click(screen.getByText('Default (from Settings)'));
    fireEvent.change(await screen.findByPlaceholderText('Search models…'), { target: { value: 'k3' } });
    fireEvent.click(await screen.findByText('kimi-k3'));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-initech', { provider: 'moonshot', model: 'kimi-k3' }));
  });
});

describe('Session settings model', () => {
  it('saves a typed model id and shows it when opened again', async () => {
    const { unmount } = renderPanel();
    await waitFor(() => expect(trigger('Default (from Settings)')).toBeTruthy());
    fireEvent.click(trigger('Default (from Settings)'));
    fireEvent.change(await screen.findByPlaceholderText('Search models…'), { target: { value: 'vendor/text-model' } });
    fireEvent.click((await screen.findAllByRole('button', { name: /Use "vendor\/text-model"/ }))[0]!);
    fireEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(async () => expect((await h.client.sessions.get('ses-initech')).model).toBe('vendor/text-model'));
    unmount();
    renderPanel();
    await waitFor(() => expect(trigger('vendor/text-model')).toBeTruthy());
    expect(await screen.findByText('Not in the catalog. Price and context size are unknown.')).toBeInTheDocument();
  });
});

describe('Session settings VPN on a phone', () => {
  const phone = (matches: boolean) =>
    vi.spyOn(window, 'matchMedia').mockImplementation(
      (query) => ({ matches, media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList,
    );

  async function withFailedVpn(runStatus: 'running' | 'stopped' = 'running', tunnelProfile = 'vpn-1') {
    await h.client.sessions.update('ses-initech', { vpnProfileId: 'vpn-1' });
    const get = h.client.sessions.get;
    vi.spyOn(h.client.sessions, 'get').mockImplementation(async (id) => {
      const session = await get(id);
      return {
        ...session,
        vpnState: session.vpnState ?? {
          status: 'failed',
          profileId: tunnelProfile,
          routes: [],
          error: 'The VPN server did not answer.',
        },
      };
    });
    const run = (await h.client.runs.list('ses-initech'))[0]!;
    vi.spyOn(h.client.runs, 'list').mockResolvedValue([{ ...run, status: runStatus }]);
  }

  afterEach(() => vi.restoreAllMocks());

  it('shows the failed tunnel and reconnects or disconnects it', async () => {
    phone(true);
    await withFailedVpn();
    renderPanel();
    const section = within(await screen.findByRole('region', { name: 'VPN status' }));
    expect(await section.findByText('Failed')).toBeInTheDocument();
    expect(section.getByText('The VPN server did not answer.')).toBeInTheDocument();
    fireEvent.click(section.getByRole('button', { name: 'Reconnect' }));
    expect(await section.findByText('Connected')).toBeInTheDocument();
    expect(section.queryByText('The VPN server did not answer.')).toBeNull();
    fireEvent.click(section.getByRole('button', { name: 'Disconnect' }));
    expect(await section.findByText('Off')).toBeInTheDocument();
    expect(section.getByRole('button', { name: 'Reconnect' })).toBeDisabled();
  });

  it('still says that the tunnel failed after the run has ended', async () => {
    phone(true);
    await withFailedVpn('stopped');
    renderPanel();
    const section = within(await screen.findByRole('region', { name: 'VPN status' }));
    expect(await section.findByText('The VPN server did not answer.')).toBeInTheDocument();
    expect(section.getByText('Failed')).toBeInTheDocument();
    expect(section.queryByText('Off')).toBeNull();
  });

  it('can still reconnect the tunnel of the run after another profile was picked', async () => {
    phone(true);
    await withFailedVpn('running', 'vpn-2');
    const reconnect = vi.spyOn(h.client.vpn, 'reconnect');
    renderPanel();
    const section = within(await screen.findByRole('region', { name: 'VPN status' }));
    const button = section.getByRole('button', { name: 'Reconnect' });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    await waitFor(() => expect(reconnect).toHaveBeenCalledWith('ses-initech'));
  });

  it('is left out without a VPN profile and on a desktop, where the header has it', async () => {
    const media = phone(true);
    const { unmount } = renderPanel();
    await screen.findByText(/Changes apply to the next run/);
    expect(screen.queryByRole('region', { name: 'VPN status' })).toBeNull();
    unmount();

    media.mockRestore();
    phone(false);
    await withFailedVpn();
    renderPanel();
    await screen.findByText(/Changes apply to the next run/);
    expect(screen.queryByRole('region', { name: 'VPN status' })).toBeNull();
  });
});
