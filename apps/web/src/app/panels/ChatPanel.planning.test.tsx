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
  it('shows the planning divider, one editable card and older cards as a line', async () => {
    renderPanel();
    const card = await latestCard();
    expect(screen.getByText(/^Planning, /)).toBeInTheDocument();
    expect(document.querySelectorAll('[data-card="settings"]')).toHaveLength(1);
    expect(screen.getByText(/^Settings: Lame \(Hack The Box\), Network, 10\.10\.10\.3, VPN/)).toBeInTheDocument();
    expect(within(card).getByText('Noise profile')).toHaveClass('text-accent');
    expect(within(card).getByText('Rules of engagement')).toHaveClass('text-accent');
    expect(within(card).getByText('Name')).toHaveClass('text-faint');
    expect(within(card).getByText('Aggressive')).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Start run' })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Keep planning' })).toBeInTheDocument();
    expect(box()).toHaveAttribute('placeholder', 'Reply to the planner...');
    expect(screen.queryByRole('button', { name: 'Priority message' })).toBeNull();
  });

  it('writes a field edited in the card to the draft right away', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    const card = await latestCard();
    fireEvent.click(within(card).getByRole('button', { name: 'Edit client' }));
    const input = within(card).getByRole('textbox', { name: 'Client' });
    fireEvent.change(input, { target: { value: 'HTB lab' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-lame', { client: 'HTB lab' }));
    expect(await within(card).findByText('HTB lab')).toBeInTheDocument();

    fireEvent.click(within(card).getByRole('button', { name: 'Edit noise profile' }));
    fireEvent.click(within(card).getByRole('button', { name: 'Quiet' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('ses-lame', { noiseProfile: 'quiet' }));
  });

  it('picking a proxy in the card clears the VPN', async () => {
    const update = vi.spyOn(h.client.sessions, 'update');
    renderPanel();
    const card = await latestCard();
    fireEvent.click(within(card).getByRole('button', { name: 'Edit egress' }));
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

  it('offers /start and /settings while planning and nothing that needs a run', async () => {
    const start = vi.spyOn(h.client.sessions, 'start');
    renderPanel();
    await latestCard();
    fireEvent.change(box(), { target: { value: '/' } });
    const names = screen.getAllByRole('option').map((o) => o.querySelector('span')?.textContent);
    expect(names).toEqual(['/start', '/settings']);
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
