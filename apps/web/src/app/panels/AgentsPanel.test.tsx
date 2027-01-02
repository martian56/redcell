import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Router, useLocation } from 'react-router-dom';
import type { Agent } from '@redcell/api-client';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({ nodes: [] as unknown[], mobile: false }));

vi.mock('@/lib/api', () => ({ useApi: () => ({ agents: { graph: async () => ({ nodes: h.nodes, edges: [] }) } }) }));
vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.mobile }));

import { AgentsPanel } from './AgentsPanel';

const ago = (sec: number) => new Date(Date.now() - sec * 1000).toISOString();

function agent(id: string, extra: Partial<Agent> = {}): Agent {
  return {
    id, runId: 'run-1', name: id, role: 'executor', status: 'done', parentId: 'orch', action: '', calls: 3,
    startedAt: ago(600), finishedAt: ago(480), ...extra,
  };
}

let search = '';
function Probe() {
  search = useLocation().search;
  return null;
}

async function renderPanel(url = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter initialEntries={[url]}>
      <QueryClientProvider client={qc}>
        <AgentsPanel />
        <Probe />
      </QueryClientProvider>
    </MemoryRouter>,
  );
  await screen.findByText('orch');
}

const group = (name: string) => screen.getByRole('region', { name: `${name} agents` });

beforeEach(() => {
  search = '';
  h.mobile = false;
  h.nodes = [
    agent('orch', { role: 'root', status: 'running', parentId: undefined, finishedAt: null }),
    ...Array.from({ length: 7 }, (_, i) => agent(`done-${i}`, { objective: `Finished job ${i}`, findingsCount: i })),
    agent('web', { status: 'running', objective: 'Test the login form', action: 'sqlmap -u /login', finishedAt: null, startedAt: ago(75) }),
    agent('idor', { status: 'waiting', objective: 'Check orders', finishedAt: null }),
    agent('admin', { status: 'failed', objective: 'Try the admin page', outcome: 'The host blocked us' }),
  ];
  useUI.setState({ activeRunId: 'run-1', selection: null });
});

describe('agents list', () => {
  it('groups agents by status in order and collapses a long done group', async () => {
    await renderPanel();
    expect(screen.getAllByRole('region').map((r) => r.getAttribute('aria-label'))).toEqual([
      'Running agents', 'Waiting agents', 'Failed agents', 'Done agents',
    ]);
    expect(within(group('Running')).getByText('Test the login form')).toBeInTheDocument();
    expect(within(group('Running')).getByText('sqlmap -u /login')).toBeInTheDocument();
    expect(within(group('Running')).getByText(/^1m 1\ds$/)).toBeInTheDocument();
    expect(within(group('Failed')).getByText('The host blocked us')).toBeInTheDocument();
    expect(screen.queryByText('Finished job 2')).not.toBeInTheDocument();

    fireEvent.click(within(group('Done')).getByRole('button', { expanded: false }));
    expect(screen.getByText('Finished job 2')).toBeInTheDocument();
    expect(within(group('Done')).getByText('2 findings')).toBeInTheDocument();
    expect(search).toBe('?agentDone=open');
  });

  it('selects the agent and brings a background Context tab to the front', async () => {
    useWorkspace.getState().reset();
    const contextTile = () => Object.values(useWorkspace.getState().tiles).find((t) => t.panels.includes('context'));
    expect(contextTile()?.active).toBe('feed');
    await renderPanel();
    fireEvent.click(screen.getByText('Test the login form'));
    expect(useUI.getState().selection).toEqual({ type: 'agent', id: 'web' });
    expect(contextTile()?.active).toBe('context');
  });

  it('filters by status and keeps the filter in the URL', async () => {
    await renderPanel();
    fireEvent.click(screen.getByRole('button', { name: '1 failed' }));
    fireEvent.click(screen.getByRole('button', { name: '1 waiting' }));
    expect(screen.getAllByRole('region')).toHaveLength(2);
    expect(new URLSearchParams(search).get('agentStatus')).toBe('waiting,failed');
  });

  it('searches objectives, shows matches inside the done group and saves the text', async () => {
    await renderPanel();
    fireEvent.change(screen.getByLabelText(/Search agents/), { target: { value: 'job 4' } });
    expect(screen.getByText('Finished job 4')).toBeInTheDocument();
    expect(screen.queryByText('Test the login form')).not.toBeInTheDocument();
    await waitFor(() => expect(new URLSearchParams(search).get('agentSearch')).toBe('job 4'));
  });

  it('restores filters from the URL', async () => {
    await renderPanel('/?agentStatus=failed&agentSearch=admin');
    expect(screen.getAllByRole('region')).toHaveLength(1);
    expect(screen.getByRole('button', { name: '1 failed' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText(/Search agents/)).toHaveValue('admin');
  });

  it('renders old rows that have no objective and no times', async () => {
    const old = { startedAt: undefined, finishedAt: undefined };
    h.nodes = [agent('orch', { role: 'root', ...old }), agent('legacy', { action: 'mapped 3 hosts', ...old })];
    await renderPanel();
    expect(within(group('Done')).getByText('mapped 3 hosts')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|undefined|null/);
  });

  it('shows agents of a stopped run in their own group', async () => {
    h.nodes = [agent('orch', { role: 'root', status: 'idle' }), agent('cut', { status: 'idle', outcome: 'Stopped before it finished' })];
    await renderPanel();
    expect(within(group('Stopped')).getByText('Stopped before it finished')).toBeInTheDocument();
  });

  it('shows each agent status as text when sorted by tokens', async () => {
    await renderPanel();
    fireEvent.click(screen.getByText('Sort by status'));
    fireEvent.click(within(screen.getByRole('listbox')).getByText('Tokens'));
    expect(screen.queryByRole('region')).not.toBeInTheDocument();
    const failedRow = screen.getByRole('button', { name: /Try the admin page/ });
    expect(within(failedRow).getByText('Failed')).toBeInTheDocument();
    const runningRow = screen.getByRole('button', { name: /Test the login form/ });
    expect(within(runningRow).getByText('Running')).toBeInTheDocument();
    expect(new URLSearchParams(search).get('agentSort')).toBe('tokens');
  });

  it('does not repeat the Done status label on rows grouped under Done', async () => {
    await renderPanel('/?agentDone=open');
    const doneRow = within(group('Done')).getByRole('button', { name: /Finished job 2/ });
    expect(within(doneRow).queryByText('Done')).not.toBeInTheDocument();
  });
});

describe('agents graph', () => {
  it('switches view through the URL and folds the finished agents', async () => {
    await renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Graph' }));
    expect(search).toBe('?agentView=graph');
    const stack = screen.getByRole('button', { name: '7 done', expanded: false });
    expect(screen.queryByRole('button', { name: 'done-3, done' })).not.toBeInTheDocument();
    fireEvent.click(stack);
    expect(screen.getByRole('button', { name: 'done-3, done' })).toBeInTheDocument();
    expect(document.querySelectorAll('path[data-status="running"]')).toHaveLength(1);
  });

  it('stops following when the background is dragged', async () => {
    await renderPanel('/?agentView=graph');
    const surface = screen.getByRole('group', { name: 'Agent graph' });
    surface.setPointerCapture = vi.fn();
    const canvas = screen.getByTestId('agent-graph-canvas');
    const follow = screen.getByRole('button', { name: 'Follow' });
    expect(follow).toHaveAttribute('aria-pressed', 'true');
    const before = canvas.style.transform;
    const send = (type: string, x: number) =>
      act(() => void surface.dispatchEvent(new MouseEvent(type, { bubbles: true, button: 0, clientX: x, clientY: 50 })));
    send('pointerdown', 50);
    send('pointermove', 90);
    send('pointerup', 90);
    expect(canvas.style.transform).not.toBe(before);
    expect(follow).toHaveAttribute('aria-pressed', 'false');
  });

  it('shows only the list on a phone', async () => {
    h.mobile = true;
    await renderPanel('/?agentView=graph');
    expect(screen.queryByRole('button', { name: 'Graph' })).not.toBeInTheDocument();
    expect(group('Running')).toBeInTheDocument();
  });
});

describe('while the router has not caught up with the URL yet', () => {
  async function renderStuck() {
    const navigator = { createHref: () => '', go: vi.fn(), push: vi.fn(), replace: vi.fn() };
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <Router location="/" navigator={navigator}>
        <QueryClientProvider client={qc}>
          <AgentsPanel />
        </QueryClientProvider>
      </Router>,
    );
    await screen.findByText('orch');
    return navigator;
  }

  const pressed = (name: string) => screen.getByRole('button', { name }).getAttribute('aria-pressed');

  it('changes the switch and the view together', async () => {
    const navigator = await renderStuck();
    fireEvent.click(screen.getByRole('button', { name: 'Graph' }));
    expect([pressed('List'), pressed('Graph')]).toEqual(['false', 'true']);
    expect(screen.getByTestId('agent-graph-canvas')).toBeInTheDocument();
    expect(screen.queryByRole('region')).not.toBeInTheDocument();
    expect(navigator.replace).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'List' }));
    expect([pressed('List'), pressed('Graph')]).toEqual(['true', 'false']);
    expect(screen.queryByTestId('agent-graph-canvas')).not.toBeInTheDocument();
    expect(group('Running')).toBeInTheDocument();
  });

  it('applies status filters and the done toggle at once', async () => {
    await renderStuck();
    fireEvent.click(within(group('Done')).getByRole('button', { expanded: false }));
    expect(screen.getByText('Finished job 2')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '1 failed' }));
    fireEvent.click(screen.getByRole('button', { name: '1 waiting' }));
    expect([pressed('1 failed'), pressed('1 waiting')]).toEqual(['true', 'true']);
    expect(screen.getAllByRole('region')).toHaveLength(2);
  });
});
