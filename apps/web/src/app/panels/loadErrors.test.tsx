import type { ComponentType } from 'react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

const h = vi.hoisted(() => {
  const down = async (): Promise<never> => {
    throw Object.assign(new Error('503 Service Unavailable on /x'), { status: 503 });
  };
  const failing = new Proxy({}, { get: (_t, key) => (key === 'subscribe' ? () => () => undefined : down) });
  const working: Record<string, Record<string, unknown>> = {};
  const api = new Proxy({} as Record<string, unknown>, {
    get: (_t, area: string) =>
      new Proxy({}, { get: (_a, key: string) => working[area]?.[key] ?? Reflect.get(failing, key) }),
  });
  return { api, working };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api, fileDownloadUrl: (id: string) => id }));

import { useUI } from '@/store/ui';
import { AgentsPanel } from './AgentsPanel';
import { AttackSurfacePanel } from './AttackSurfacePanel';
import { ChatPanel } from './ChatPanel';
import { CoveragePanel } from './CoveragePanel';
import { FilesPanel } from './FilesPanel';
import { FindingsPanel } from './FindingsPanel';
import { IntelPanel } from './IntelPanel';
import { InterceptionPanel } from './InterceptionPanel';
import { ListenersPanel } from './ListenersPanel';
import { LiveFeedPanel } from './LiveFeedPanel';
import { LootPanel } from './LootPanel';
import { PlanPanel } from './PlanPanel';
import { ProxyPanel } from './ProxyPanel';
import { ReportsPanel } from './ReportsPanel';
import { SessionSettingsPanel } from './SessionSettingsPanel';
import { TerminalsPanel } from './TerminalsPanel';

function show(Panel: ComponentType) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Panel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
});

beforeEach(() => {
  useUI.setState({ activeSessionId: 'ses-1', activeRunId: 'run-1', selection: null });
});

afterEach(() => {
  for (const area of Object.keys(h.working)) delete h.working[area];
  useUI.setState({ activeSessionId: null, activeRunId: null });
});

describe('a panel whose data did not load', () => {
  it.each<[string, ComponentType, string, RegExp]>([
    ['Agents', AgentsPanel, 'the agents', /No active run/],
    ['Attack surface', AttackSurfacePanel, 'the hosts', /No hosts mapped/],
    ['Coverage', CoveragePanel, 'the coverage', /No coverage data|No hosts mapped/],
    ['Files', FilesPanel, 'the files', /No files staged/],
    ['Findings', FindingsPanel, 'the findings', /No findings yet/],
    ['Intel', IntelPanel, 'the intel', /No intel yet/],
    ['Interception', InterceptionPanel, 'the pending interceptions', /No pending interceptions/],
    ['Listeners', ListenersPanel, 'the listeners', /No listeners yet/],
    ['Activity', LiveFeedPanel, 'the activity', /Waiting for activity/],
    ['Loot', LootPanel, 'the loot', /No loot collected/],
    ['Plan', PlanPanel, 'the plan', /No plan yet/],
    ['Traffic', ProxyPanel, 'the traffic', /No proxy activity/],
    ['Reports', ReportsPanel, 'the reports', /No reports yet/],
    ['Session settings', SessionSettingsPanel, 'the session', /No active session/],
    ['Terminals', TerminalsPanel, 'the shells', /No shells open/],
    ['Chat', ChatPanel, 'the earlier messages', /What should the orchestrator do next|What are you testing/],
  ])('%s says so and offers a retry', async (_name, Panel, what, emptyText) => {
    show(Panel);
    expect(await screen.findByText(`Could not load ${what}.`)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(emptyText);
  });

  it('covers the other interception tabs', async () => {
    show(InterceptionPanel);
    fireEvent.click(screen.getByRole('button', { name: 'Rules' }));
    expect(await screen.findByText('Could not load the rules.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'History' }));
    expect(await screen.findByText('Could not load the past decisions.')).toBeInTheDocument();
  });

  it('shows the data once a retry works', async () => {
    show(FindingsPanel);
    const retry = await screen.findByRole('button', { name: 'Try again' });
    h.working.findings = { list: async () => [] };
    fireEvent.click(retry);
    expect(await screen.findByText('No findings yet. Create a finding to get started.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('keeps the error in place while the next attempt is on its way', async () => {
    show(FindingsPanel);
    const retry = await screen.findByRole('button', { name: 'Try again' });
    let answer: (v: unknown[]) => void = () => undefined;
    h.working.findings = { list: () => new Promise((r) => (answer = r)) };
    fireEvent.click(retry);
    await waitFor(() => expect(retry).toBeDisabled());
    expect(screen.getByRole('alert')).toBeInTheDocument();
    await act(async () => answer([]));
    expect(await screen.findByText('No findings yet. Create a finding to get started.')).toBeInTheDocument();
  });

  it.each<[string, ComponentType, string, string]>([
    ['chat', ChatPanel, 'chat', 'sessionHistory'],
    ['activity', LiveFeedPanel, 'events', 'history'],
  ])('keeps the %s error until the retry has settled', async (_name, Panel, area, method) => {
    h.working.chat = { queue: async () => [] };
    show(Panel);
    const retry = await screen.findByRole('button', { name: 'Try again' });
    let refuse: (err: Error) => void = () => undefined;
    let answer: (v: unknown[]) => void = () => undefined;
    h.working[area] = { [method]: () => new Promise((yes, no) => { answer = yes; refuse = no; }) };
    fireEvent.click(retry);
    await waitFor(() => expect(retry).toBeDisabled());
    expect(screen.getByRole('alert')).toBeInTheDocument();
    await act(async () => refuse(new Error('503')));
    await waitFor(() => expect(retry).toBeEnabled());
    expect(screen.getByRole('alert')).toBeInTheDocument();
    fireEvent.click(retry);
    await waitFor(() => expect(retry).toBeDisabled());
    await act(async () => answer([]));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });

  it('loads the earlier chat messages after a retry', async () => {
    h.working.chat = { queue: async () => [] };
    show(ChatPanel);
    const retry = await screen.findByRole('button', { name: 'Try again' });
    h.working.chat = {
      sessionHistory: async () => [
        { id: 'm1', runId: 'run-1', role: 'assistant', text: 'The scan is done', ts: '2026-12-01T09:01:00Z' },
      ],
    };
    fireEvent.click(retry);
    expect(await screen.findByText('The scan is done')).toBeInTheDocument();
    expect(screen.queryByText('Could not load the earlier messages.')).toBeNull();
  });
});
