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

describe('Session settings loading', () => {
  it('shows a spinner instead of saying there is no session while loading', async () => {
    const get = h.client.sessions.get.bind(h.client.sessions);
    let resolveSession: (value: Awaited<ReturnType<typeof get>>) => void = () => undefined;
    vi.spyOn(h.client.sessions, 'get').mockReturnValue(
      new Promise((resolve) => {
        resolveSession = resolve;
      }),
    );

    const { container } = renderPanel();
    expect(screen.queryByText('No active session.')).toBeNull();
    expect(container.querySelector('.animate-spin')).toBeInTheDocument();

    resolveSession(await get('ses-initech'));
    expect(await screen.findByText(/Changes apply to the next run/)).toBeInTheDocument();
  });

  it('says there is no active session when no session is selected', () => {
    h.ui.activeSessionId = null;
    renderPanel();
    expect(screen.getByText('No active session.')).toBeInTheDocument();
  });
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

  it('warns that raw tools bypass the egress proxy', async () => {
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    expect(screen.queryByText(/ignore those variables/)).not.toBeInTheDocument();
    await pick('Direct (no proxy)', 'residential-eu-1');
    expect(screen.getByText(/nmap, netcat, hydra and ssh ignore those variables/)).toBeInTheDocument();
    await pick('residential-eu-1', 'Direct (no proxy)');
    expect(screen.queryByText(/ignore those variables/)).not.toBeInTheDocument();
  });

  it('warns about raw tools on a mobile session with a proxy too', async () => {
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('Direct (no proxy)', 'residential-eu-1');
    fireEvent.click(screen.getByRole('button', { name: 'Mobile' }));
    expect(screen.getByText('A VPN is not available for mobile sessions.')).toBeInTheDocument();
    expect(screen.getByText(/nmap, netcat, hydra and ssh ignore those variables/)).toBeInTheDocument();
  });

  it('saves only what changed and never a proxy next to the VPN', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    await waitFor(() => expect(trigger('No VPN')).toBeTruthy());
    await pick('No VPN', 'HackTheBox EU');
    const client = screen.getByPlaceholderText('ACME Corp');
    fireEvent.change(client, { target: { value: 'Initech Ltd' } });
    expect(client.closest('[data-unsaved]')).toHaveAttribute('data-unsaved', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('ses-initech', { vpnProfileId: 'vpn-1', client: 'Initech Ltd' }),
    );
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Settings saved', 'success'));
    expect(client.closest('[data-unsaved]')).toHaveAttribute('data-unsaved', 'false');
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

describe('Session settings exclusions', () => {
  it('loads, edits and saves exclusions and keeps them on reopen', async () => {
    await h.client.sessions.update('ses-initech', { exclusions: ['admin.example.com'] });
    const update = vi.spyOn(h.client.sessions, 'update');
    const { unmount } = renderPanel();
    const field = (await screen.findByLabelText(/^Exclusions/)) as HTMLTextAreaElement;
    expect(field.value).toBe('admin.example.com');
    expect(screen.getByText(/exclusions and interception mode apply right away/i)).toBeInTheDocument();

    fireEvent.change(field, { target: { value: ' admin.example.com:8443 \n\n10.0.0.5\n10.0.0.5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('ses-initech', { exclusions: ['admin.example.com:8443', '10.0.0.5'] }),
    );
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Settings saved', 'success'));
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();

    unmount();
    renderPanel();
    expect(((await screen.findByLabelText(/^Exclusions/)) as HTMLTextAreaElement).value).toBe(
      'admin.example.com:8443\n10.0.0.5',
    );
  });

  it('clears exclusions to an empty list and restores saved values on discard', async () => {
    await h.client.sessions.update('ses-initech', { exclusions: ['admin.example.com', '10.0.0.5'] });
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    const field = (await screen.findByLabelText(/^Exclusions/)) as HTMLTextAreaElement;
    expect(field.value).toBe('admin.example.com\n10.0.0.5');

    fireEvent.change(field, { target: { value: 'payroll' } });
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(field.value).toBe('admin.example.com\n10.0.0.5');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();

    fireEvent.change(field, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-initech', { exclusions: [] }));
    await waitFor(async () => expect((await h.client.sessions.get('ses-initech')).exclusions).toEqual([]));
  });

  it('hides exclusions on code and mobile sessions and shows them on general, network and osint', async () => {
    renderPanel();
    expect(await screen.findByLabelText(/^Exclusions/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Code' }));
    expect(screen.queryByLabelText(/^Exclusions/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Mobile' }));
    expect(screen.queryByLabelText(/^Exclusions/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'General' }));
    expect(screen.getByLabelText(/^Exclusions/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'OSINT' }));
    expect(screen.getByLabelText(/^Exclusions/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Network' }));
    expect(screen.getByLabelText(/^Exclusions/)).toBeInTheDocument();
  });

  it('saves exclusions alongside scope and targets when starting a planning session', async () => {
    const draft = await h.client.sessions.createDraft({});
    h.ui.activeSessionId = draft.id;
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    await screen.findByRole('button', { name: 'Start run' });

    fireEvent.click(screen.getByRole('button', { name: 'Network' }));
    fireEvent.change(screen.getByPlaceholderText(/example\.com 10\.0\.0\.0/), { target: { value: '*.acme.com' } });
    fireEvent.change(screen.getByPlaceholderText('https://app.example.com'), { target: { value: 'https://app.acme.com' } });
    fireEvent.change(screen.getByLabelText(/^Exclusions/), { target: { value: 'admin.acme.com\n10.0.0.5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(draft.id, {
        kind: 'network',
        scope: ['*.acme.com'],
        targets: ['https://app.acme.com'],
        exclusions: ['admin.acme.com', '10.0.0.5'],
      }),
    );
    await waitFor(async () => expect((await h.client.sessions.get(draft.id)).exclusions).toEqual(['admin.acme.com', '10.0.0.5']));
  });

  it('shows inline validation feedback when exclusions are refused and clears it on edit or discard', async () => {
    const detail =
      'These exclusions are not a host, wildcard, IP, range, CIDR or URL: payroll intranet. Put other limits in the rules of engagement.';
    vi.spyOn(h.client.sessions, 'update').mockRejectedValue(
      Object.assign(new Error('422'), { status: 422, detail }),
    );
    renderPanel();
    const field = (await screen.findByLabelText(/^Exclusions/)) as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: 'payroll intranet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(detail);

    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(field.value).toBe('');

    fireEvent.change(field, { target: { value: 'payroll intranet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(detail);

    fireEvent.change(field, { target: { value: 'payroll' } });
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('does not let a save in progress be discarded', async () => {
    let refuse: (err: unknown) => void = () => undefined;
    vi.spyOn(h.client.sessions, 'update').mockReturnValue(
      new Promise((_resolve, reject) => {
        refuse = reject;
      }),
    );
    renderPanel();
    const field = (await screen.findByLabelText(/^Exclusions/)) as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: 'payroll intranet' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Discard' })).toBeDisabled());

    refuse(Object.assign(new Error('422'), { status: 422, detail: 'Refused.' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Refused.');
    expect(field.value).toBe('payroll intranet');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Discard' })).not.toBeDisabled());
  });

  it('scrolls the refusal into view and keeps what was typed', async () => {
    const original = Element.prototype.scrollIntoView;
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    try {
      vi.spyOn(h.client.sessions, 'update').mockRejectedValue(
        Object.assign(new Error('422'), { status: 422, detail: 'Refused.' }),
      );
      renderPanel();
      const field = (await screen.findByLabelText(/^Exclusions/)) as HTMLTextAreaElement;
      fireEvent.change(field, { target: { value: 'payroll intranet' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      const alert = await screen.findByRole('alert');
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalledWith({ block: 'nearest' }));
      expect(scrollIntoView.mock.instances[0]).toBe(alert);
      expect(field.value).toBe('payroll intranet');
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });
});
