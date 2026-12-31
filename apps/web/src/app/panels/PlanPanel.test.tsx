import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { EventMsg, PlanTask, Run, RunStatus } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeRunId: 'run-1' as string | null, activeSessionId: 'ses-1' };
  const state = { plan: [] as PlanTask[] };
  const listeners: ((e: EventMsg) => void)[] = [];
  const run: Run = {
    id: 'run-1', sessionId: 'ses-1', name: 'Assessment', status: 'running', phase: 'Exploitation',
    startedAt: '2026-12-01T09:00:00Z', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm',
  };
  const api = {
    runs: {
      get: vi.fn(async () => run),
      plan: vi.fn(async () => state.plan),
    },
    events: {
      subscribe: vi.fn((_runId: string, cb: (e: EventMsg) => void) => {
        listeners.push(cb);
        return () => undefined;
      }),
    },
  };
  return { ui, state, listeners, api, run };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { PlanPanel } from './PlanPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PlanPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.ui.activeRunId = 'run-1';
  h.run.status = 'running';
  h.listeners.length = 0;
  h.api.runs.plan.mockClear();
  h.state.plan = [
    { id: 't1', title: 'Map subdomains', status: 'done', note: '18 found' },
    { id: 't2', title: 'Confirm SQL injection', status: 'in_progress', note: 'sqlmap running' },
    { id: 't3', title: 'Check object references', status: 'pending' },
    { id: 't4', title: 'Brute force admin', status: 'dropped', note: 'Rate limited' },
  ];
});

describe('PlanPanel', () => {
  it('shows the summary line', async () => {
    renderPanel();
    expect(await screen.findByText('1 of 3 done, 1 in progress, 1 dropped')).toBeInTheDocument();
  });

  it('renders each task in order with its status in text', async () => {
    renderPanel();
    const list = await screen.findByRole('list', { name: 'Plan tasks' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(4);
    expect(items[0]).toHaveTextContent('Done: Map subdomains');
    expect(items[0]).toHaveTextContent('18 found');
    expect(items[1]).toHaveTextContent('In progress: Confirm SQL injection');
    expect(items[1]).toHaveAttribute('aria-current', 'step');
    expect(items[2]).toHaveTextContent('Pending: Check object references');
    expect(items[3]).toHaveTextContent('Dropped: Brute force admin');
    expect(items[3]).toHaveTextContent('Reason: Rate limited');
  });

  it('styles done, dropped and in progress titles', async () => {
    renderPanel();
    expect(await screen.findByText('Map subdomains')).toHaveClass('text-muted');
    expect(screen.getByText('Brute force admin')).toHaveClass('line-through');
    expect(screen.getByText('Confirm SQL injection')).toHaveClass('font-medium');
    expect(screen.getByText('Check object references')).toHaveClass('text-text');
  });

  it('shows the empty state when there is no plan', async () => {
    h.state.plan = [];
    renderPanel();
    expect(
      await screen.findByText('No plan yet. The orchestrator writes one when a run starts.'),
    ).toBeInTheDocument();
  });

  it.each<RunStatus>(['completed', 'stopped', 'failed'])('says that a %s run has no plan', async (status) => {
    h.run.status = status;
    h.state.plan = [];
    renderPanel();
    expect(await screen.findByText('This run ended without a plan.')).toBeInTheDocument();
    expect(screen.queryByText(/No plan yet/)).not.toBeInTheDocument();
  });

  it('still promises a plan for a paused run', async () => {
    h.run.status = 'paused';
    h.state.plan = [];
    renderPanel();
    expect(await screen.findByText(/No plan yet/)).toBeInTheDocument();
  });

  it('shows the no run state without a selected run', () => {
    h.ui.activeRunId = null;
    renderPanel();
    expect(screen.getByText('No active run.')).toBeInTheDocument();
  });

  it('refetches when a plan event arrives', async () => {
    renderPanel();
    await screen.findByText('1 of 3 done, 1 in progress, 1 dropped');
    h.state.plan = [{ id: 't1', title: 'Map subdomains', status: 'done' }];
    const event: EventMsg = { id: 'e1', ts: '2026-12-01T09:05:00Z', runId: 'run-1', source: 'orchestrator', type: 'plan', text: '[]' };
    h.listeners.forEach((cb) => cb(event));
    expect(await screen.findByText('1 of 1 done')).toBeInTheDocument();
  });
});
