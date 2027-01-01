import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  ui: { activeRunId: 'run-lame-plan' as string | null, activeSessionId: 'ses-lame' as string | null, setActiveRun: (id: string | null) => { h.ui.activeRunId = id; } },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { ChatPanel } from './ChatPanel';

beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
  configure({ asyncUtilTimeout: 4000 });
});

beforeEach(() => {
  h.client = createMockClient();
  h.ui.activeRunId = 'run-lame-plan';
  h.ui.activeSessionId = 'ses-lame';
  useToasts.setState({ toasts: [] });
  useWorkspace.getState().freshLayout('planning');
});

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ChatPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function latestCard() {
  return (await screen.findByText('Target and scope')).closest('[data-card="settings"]') as HTMLElement;
}

function box() {
  return screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement;
}

describe('planning in the session chat', () => {
  it('shows the planning divider and only the latest settings card', async () => {
    renderPanel();
    const card = await latestCard();
    expect(screen.getByText(/^Planning, /)).toBeInTheDocument();
    expect(document.querySelectorAll('[data-card="settings"]')).toHaveLength(1);
    expect(screen.queryByText(/^Settings: /)).toBeNull();
    expect(within(card).getByText('Noise profile')).toHaveClass('text-accent');
    expect(within(card).getByText('Rules of engagement')).toHaveClass('text-accent');
    expect(within(card).getByText('Name')).toHaveClass('text-faint');
    expect(within(card).getByText('Aggressive')).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Start run' })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Keep planning' })).toBeInTheDocument();
    expect(box()).toHaveAttribute('placeholder', 'Reply to the planner...');
    expect(screen.queryByRole('button', { name: 'Priority message' })).toBeNull();
  });

  it('leaves one settings line with the edited values once the run has started', async () => {
    const view = renderPanel();
    await latestCard();
    await h.client.sessions.update('ses-lame', { name: 'Lame again' });
    const { run } = await h.client.sessions.start('ses-lame');
    h.ui.activeRunId = run.id;
    view.unmount();
    renderPanel();
    expect(await screen.findByText(/^Settings: Lame again, Network, 10\.10\.10\.3, VPN/)).toBeInTheDocument();
    expect(screen.getAllByText(/^Settings: /)).toHaveLength(1);
    expect(document.querySelector('[data-card="settings"]')).toBeNull();
  });

  it('writes a field edited in the card to the draft right away', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    const card = await latestCard();
    fireEvent.click(within(card).getByRole('button', { name: 'Edit client: Hack The Box' }));
    const input = within(card).getByRole('textbox', { name: 'Client' });
    fireEvent.change(input, { target: { value: 'HTB lab' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-lame', { client: 'HTB lab' }));
    expect(await within(card).findByText('HTB lab')).toBeInTheDocument();

    fireEvent.click(within(card).getByRole('button', { name: 'Edit noise profile: Aggressive' }));
    fireEvent.click(within(card).getByRole('button', { name: 'Quiet' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-lame', { noiseProfile: 'quiet' }));
  });

  it('picking a proxy in the card clears the VPN', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    const card = await latestCard();
    fireEvent.click(within(card).getByRole('button', { name: 'Edit egress: VPN vpn-1' }));
    fireEvent.click(await within(card).findByText('HackTheBox EU'));
    fireEvent.click(await screen.findByRole('button', { name: 'No VPN' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-lame', { vpnProfileId: null }));
    await waitFor(() => expect(within(card).getByText('Direct (no proxy)').closest('button')).not.toBeDisabled());
    fireEvent.click(within(card).getByText('Direct (no proxy)'));
    fireEvent.click(await screen.findByRole('button', { name: 'residential-eu-1' }));
    await waitFor(() => expect(update).toHaveBeenLastCalledWith('ses-lame', { proxyId: 'px-1', vpnProfileId: null }));
  });

  it('starts the run from the card', async () => {
    const start = vi.spyOn(h.client.sessions, 'start');
    renderPanel();
    const card = await latestCard();
    fireEvent.click(within(card).getByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(start).toHaveBeenCalledWith('ses-lame'));
    await waitFor(() => expect(h.ui.activeRunId).not.toBe('run-lame-plan'));
    expect((await h.client.sessions.get('ses-lame')).status).toBe('active');
  });

  it('keeps Start run disabled with the reason while the draft has no target', async () => {
    await h.client.sessions.update('ses-lame', { targets: [] });
    renderPanel();
    const card = await latestCard();
    expect(within(card).getByRole('button', { name: 'Start run' })).toBeDisabled();
    expect(within(card).getByText('Add at least one target first.')).toBeInTheDocument();
  });

  it('offers /start, /settings and /compact while planning and nothing that needs a run', async () => {
    const start = vi.spyOn(h.client.sessions, 'start');
    renderPanel();
    await latestCard();
    fireEvent.change(box(), { target: { value: '/' } });
    const names = screen.getAllByRole('option').map((o) => o.querySelector('span')?.textContent);
    expect(names).toEqual(['/start', '/settings', '/compact']);
    fireEvent.change(box(), { target: { value: '/settings' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    const panels = Object.values(useWorkspace.getState().tiles).flatMap((t) => t.panels);
    expect(panels).toContain('settings');
    fireEvent.change(box(), { target: { value: '/start' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    await waitFor(() => expect(start).toHaveBeenCalledWith('ses-lame'));
    await waitFor(() => expect(h.ui.activeRunId).not.toBe('run-lame-plan'));
  });

  it('shows a start confirmation that starts the run, and a line once it is answered', async () => {
    const start = vi.spyOn(h.client.sessions, 'start');
    renderPanel();
    await latestCard();
    fireEvent.change(box(), { target: { value: 'start it please' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    const confirm = (await screen.findByText('Start the run?', {}, { timeout: 3000 })).closest('[data-card="start"]') as HTMLElement;
    fireEvent.click(within(confirm).getByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(start).toHaveBeenCalledWith('ses-lame'));
    await waitFor(() => expect(h.ui.activeRunId).not.toBe('run-lame-plan'));
  });

  it('shows the empty planning view when the draft has no messages yet', async () => {
    const session = await h.client.sessions.createDraft({});
    h.ui.activeSessionId = session.id;
    h.ui.activeRunId = session.activeRunId ?? null;
    renderPanel();
    expect(await screen.findByRole('heading', { name: 'What are you testing?' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Pentest a web app' }));
    expect(box().value).toBe('Penetration test the web application at ');
  });

  it('adds assessment files from the plus menu', async () => {
    const upload = vi.spyOn(h.client.files, 'upload');
    renderPanel();
    await latestCard();
    fireEvent.click(screen.getByRole('button', { name: 'Add context' }));
    expect(screen.getByRole('button', { name: 'Add an assessment file' })).toBeInTheDocument();
    const file = new File(['x'], 'lame.ovpn', { type: 'text/plain' });
    fireEvent.change(screen.getByLabelText('Add assessment files'), { target: { files: [file] } });
    await waitFor(() => expect(upload).toHaveBeenCalledWith('ses-lame', file, 'assessment'));
  });
});

describe('planning follow ups', () => {
  it('offers Try again and Session settings on a planner failure line', async () => {
    const original = h.client.chat.sessionHistory.bind(h.client.chat);
    vi.spyOn(h.client.chat, 'sessionHistory').mockImplementation(async (id) => [
      ...(await original(id)),
      {
        id: 'fail-1', runId: 'run-lame-plan', role: 'assistant', card: { type: 'retry' }, ts: new Date().toISOString(),
        text: 'The model moonshot/kimi-k3 failed: Rate limited. Pick another model in Session settings, then press Try again to send your message again.',
      },
    ]);
    const retry = vi.spyOn(h.client.runs, 'retryPlanning');
    renderPanel();
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(retry).toHaveBeenCalledWith('run-lame-plan'));
    fireEvent.click(screen.getByRole('button', { name: 'Open Session settings' }));
    expect(Object.values(useWorkspace.getState().tiles).flatMap((t) => t.panels)).toContain('settings');
    expect(screen.queryByText(/Resume/)).toBeNull();
  });

  it('clamps a long brief in the card and opens the full text to edit', async () => {
    const long = Array.from({ length: 12 }, (_, i) => `Line ${i + 1} of a long brief for the agents.`).join('\n');
    const original = h.client.sessions.get.bind(h.client.sessions);
    vi.spyOn(h.client.sessions, 'get').mockImplementation(async (id) => ({ ...(await original(id)), brief: long }));
    renderPanel();
    const card = await latestCard();
    const text = await within(card).findByText(/Line 1 of a long brief/);
    expect(text).toHaveClass('line-clamp-4');
    fireEvent.click(within(card).getByRole('button', { name: 'Show more' }));
    expect(text).not.toHaveClass('line-clamp-4');
    fireEvent.click(within(card).getByRole('button', { name: 'Show less' }));
    expect(text).toHaveClass('line-clamp-4');
    fireEvent.click(within(card).getByRole('button', { name: /^Edit engagement brief: / }));
    expect((within(card).getByRole('textbox', { name: 'Engagement brief' }) as HTMLTextAreaElement).value).toBe(long);
  });

  it('shows the live starting state under the first run divider', async () => {
    const view = renderPanel();
    const card = await latestCard();
    fireEvent.click(within(card).getByRole('button', { name: 'Start run' }));
    await waitFor(() => expect(h.ui.activeRunId).not.toBe('run-lame-plan'));
    view.rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <ChatPanel />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('The run is live. Where should it go?')).toBeInTheDocument();
    expect(screen.getByText(/^Retired Hack The Box machine\. Get\.\.\., /)).toBeInTheDocument();
    expect(screen.getAllByRole('status').length).toBeGreaterThan(0);
  });
});
