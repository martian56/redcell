import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { EventMsg, Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { sessionId: 'ses-1', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Recon' };
  const runs = [
    { ...base, id: 'run-2', name: 'Retest', status: 'running', startedAt: '2026-12-02T10:00:00Z' },
    { ...base, id: 'run-1', name: 'Full assessment', status: 'completed', startedAt: '2026-12-01T09:00:00Z' },
  ] as Run[];
  const chat = vi.fn((_runId: string, _fn: unknown) => () => undefined);
  const events = vi.fn((_runId: string, _fn: unknown) => () => undefined);
  const notifications = vi.fn((_fn: unknown) => () => undefined);
  const intelGet = vi.fn(async (_id: string) => ({ entities: [], relations: [] }));
  const filesList = vi.fn(async (_id: string) => []);
  return {
    intelGet,
    filesList,
    runs,
    chat,
    events,
    notifications,
    api: {
      chat: { subscribe: chat },
      events: { subscribe: events },
      notifications: { subscribe: notifications },
      intel: { get: intelGet },
      files: { list: filesList },
      runs: { list: vi.fn(async () => runs), get: vi.fn(async (id: string) => runs.find((r) => r.id === id)) },
    },
  };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/lib/notify', () => ({ browserNotify: vi.fn(), requestNotifyPermission: vi.fn(async () => undefined) }));
vi.mock('@/components/ui/toast', () => ({ notifyToast: vi.fn() }));

import type { Notification } from '@redcell/api-client';
import { browserNotify } from '@/lib/notify';
import { notifyToast } from '@/components/ui/toast';
import { useIntel, useFiles } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { LiveNotifier } from './LiveNotifier';

describe('LiveNotifier', () => {
  afterEach(() => {
    useUI.setState({ activeRunId: null, activeSessionId: null });
    vi.mocked(browserNotify).mockClear();
    vi.mocked(notifyToast).mockClear();
  });

  it('keeps listening to the live run while an earlier run is on screen', async () => {
    useUI.setState({ activeRunId: 'run-1', activeSessionId: 'ses-1' });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.chat).toHaveBeenLastCalledWith('run-2', expect.any(Function), expect.any(Function)));
  });

  it('alerts in the tab and the browser when a run starts waiting for an answer', async () => {
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.notifications).toHaveBeenCalled());
    const push = h.notifications.mock.calls[0]![0] as (n: Notification) => void;
    push({
      id: 'ntf-q',
      kind: 'operator_question',
      title: 'A run is waiting for your answer',
      body: 'Acme: Raise to full?',
      link: 'sessions/ses-1?run=run-2&ask=msg-q',
      read: false,
      createdAt: '2026-12-02T10:05:00Z',
    });
    expect(notifyToast).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'A run is waiting for your answer', tone: 'critical' }),
    );
    expect(browserNotify).toHaveBeenCalledWith(
      'REDCELL: a run is waiting for your answer',
      expect.objectContaining({ tag: 'q-ntf-q', requireInteraction: true }),
    );
  });

  it('alerts in the tab and the browser when a run waits for approval', async () => {
    h.notifications.mockClear();
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidate = vi.spyOn(qc, 'invalidateQueries');
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.notifications).toHaveBeenCalled());
    const push = h.notifications.mock.calls[0]![0] as (n: Notification) => void;
    push({
      id: 'ntf-a',
      kind: 'operator_approval',
      title: 'A run is waiting for approval',
      body: 'Acme: shell_exec: id',
      link: 'sessions/ses-1?run=run-2&approve=ie-1',
      read: false,
      createdAt: '2026-12-02T10:05:00Z',
    });
    expect(notifyToast).toHaveBeenCalledWith(
      expect.objectContaining({ title: 'A run is waiting for approval', tone: 'critical' }),
    );
    expect(browserNotify).toHaveBeenCalledWith(
      'REDCELL: a run is waiting for approval',
      expect.objectContaining({ tag: 'a-ntf-a', requireInteraction: true }),
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['interception-events'] });
  });

  it('shows the budget stop notification as a warning, not a success', async () => {
    h.notifications.mockClear();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.notifications).toHaveBeenCalled());
    const push = h.notifications.mock.calls[0]![0] as (n: Notification) => void;
    const base = { id: 'ntf-b', kind: 'run_completed' as const, read: false, createdAt: '2026-12-02T10:05:00Z' };
    push({ ...base, title: 'Run stopped at the budget limit', body: 'Acme: Stopped at the budget limit' });
    expect(notifyToast).toHaveBeenLastCalledWith(expect.objectContaining({ tone: 'warning' }));
    push({ ...base, title: 'Run completed', body: 'Acme run finished.' });
    expect(notifyToast).toHaveBeenLastCalledWith(expect.objectContaining({ tone: 'success' }));
  });

  it('shows one toast for a new finding, in the color of its severity', async () => {
    h.notifications.mockClear();
    h.events.mockClear();
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.events).toHaveBeenCalled());
    const push = h.notifications.mock.calls[0]![0] as (n: Notification) => void;
    const event = h.events.mock.calls[0]![1] as (e: unknown) => void;
    push({ id: 'ntf-f', kind: 'finding', title: 'Critical finding', body: 'SQL injection', read: false, createdAt: '2026-12-02T10:05:00Z' });
    event({ id: 'ev-1', type: 'finding', source: 'orchestrator', text: '[critical] SQL injection @ /login' });
    expect(notifyToast).toHaveBeenCalledTimes(1);
    expect(notifyToast).toHaveBeenCalledWith(expect.objectContaining({ title: 'Critical finding', tone: 'critical' }));
    expect(browserNotify).toHaveBeenCalledTimes(1);
  });

  it('reads the findings, shells and listeners again when one of them changes after the run ended', async () => {
    h.notifications.mockClear();
    h.events.mockClear();
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidate = vi.spyOn(qc, 'invalidateQueries');
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.events).toHaveBeenCalled());
    const push = h.notifications.mock.calls[0]![0] as (n: Notification) => void;
    const event = h.events.mock.calls.at(-1)![1] as (e: unknown) => void;
    push({ id: 'ntf-r', kind: 'finding', title: 'Retest fixed: SQL injection', body: '', read: false, createdAt: '2026-12-02T10:05:00Z' });
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['findings'] }), { timeout: 3000 });
    event({ id: 'ev-s', type: 'net', source: 'listener', text: 'caught reverse shell sh-1 from 10.0.0.5:4444' });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['shells', 'ses-1'] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['listeners', 'ses-1'] });
  });

  const REASON = 'Stopped at the budget limit: the token budget ran out (100 tokens), 2 plan items not done';

  async function stopWith(failureReason: string | null) {
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(qc.getQueryData<Run>(['run', 'run-2'])?.status).toBe('running'));
    await act(async () => {
      qc.setQueryData<Run>(['run', 'run-2'], (r) => ({ ...r!, status: 'stopped', failureReason }));
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
  }

  it('raises a browser notification with the reason when a limit stops the run', async () => {
    await stopWith(REASON);
    await waitFor(() =>
      expect(browserNotify).toHaveBeenCalledWith(
        'REDCELL: run stopped at the budget limit',
        expect.objectContaining({ body: REASON, tag: 'st-run-2' }),
      ),
    );
  });

  it('stays silent when the operator stops the run', async () => {
    await stopWith(null);
    expect(browserNotify).not.toHaveBeenCalled();
  });

  it('does not report an older completed run as newly completed when the live run stops', async () => {
    useUI.setState({ activeRunId: 'run-1', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(qc.getQueryData<Run>(['run', 'run-2'])?.status).toBe('running'));
    await act(async () => {
      qc.setQueryData<Run[]>(['runs', 'ses-1'], (list) =>
        (list ?? []).map((r) => (r.id === 'run-2' ? { ...r, status: 'stopped', failureReason: null } : r)),
      );
      qc.setQueryData<Run>(['run', 'run-2'], (r) => ({ ...r!, status: 'stopped', failureReason: null }));
    });
    await waitFor(() => expect(qc.getQueryData<Run>(['run', 'run-1'])?.status).toBe('completed'));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(browserNotify).not.toHaveBeenCalled();
  });

  it.each([
    ['completed', 'REDCELL: run completed'],
    ['failed', 'REDCELL: run failed'],
  ] as const)('raises a browser notification when the same run becomes %s', async (nextStatus, expectedTitle) => {
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(qc.getQueryData<Run>(['run', 'run-2'])?.status).toBe('running'));
    await act(async () => {
      qc.setQueryData<Run>(['run', 'run-2'], (r) => ({ ...r!, status: nextStatus }));
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    await waitFor(() =>
      expect(browserNotify).toHaveBeenCalledWith(expectedTitle, expect.objectContaining({ tag: 'st-run-2' })),
    );
  });

  it('notifies once for run-2 completing in the runs list before its single-run query updates while run-1 is on screen', async () => {
    useUI.setState({ activeRunId: 'run-1', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(qc.getQueryData<Run>(['run', 'run-2'])?.status).toBe('running'));
    await act(async () => {
      qc.setQueryData<Run[]>(['runs', 'ses-1'], (list) =>
        (list ?? []).map((r) => (r.id === 'run-2' ? { ...r, status: 'completed' } : r)),
      );
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    await waitFor(() =>
      expect(browserNotify).toHaveBeenCalledWith(
        'REDCELL: run completed',
        expect.objectContaining({ tag: 'st-run-2', onClick: expect.any(Function) }),
      ),
    );
    expect(browserNotify).toHaveBeenCalledTimes(1);

    await act(async () => {
      qc.setQueryData<Run>(['run', 'run-2'], (r) => ({ ...r!, status: 'completed' }));
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(browserNotify).toHaveBeenCalledTimes(1);
  });

  it('notifies for run-2 budget stop in the runs list before its single-run query updates while run-1 is on screen', async () => {
    useUI.setState({ activeRunId: 'run-1', activeSessionId: 'ses-1' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(qc.getQueryData<Run>(['run', 'run-2'])?.status).toBe('running'));
    await act(async () => {
      qc.setQueryData<Run[]>(['runs', 'ses-1'], (list) =>
        (list ?? []).map((r) => (r.id === 'run-2' ? { ...r, status: 'stopped', failureReason: REASON } : r)),
      );
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    await waitFor(() =>
      expect(browserNotify).toHaveBeenCalledWith(
        'REDCELL: run stopped at the budget limit',
        expect.objectContaining({ body: REASON, tag: 'st-run-2', onClick: expect.any(Function) }),
      ),
    );
    expect(browserNotify).toHaveBeenCalledTimes(1);
  });

  function Panels() {
    useIntel('ses-1');
    useFiles('ses-1');
    return null;
  }

  async function openPanels() {
    h.events.mockClear();
    h.intelGet.mockClear();
    h.filesList.mockClear();
    useUI.setState({ activeRunId: 'run-2', activeSessionId: 'ses-1' });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <LiveNotifier />
          <Panels />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.events).toHaveBeenCalledWith('run-2', expect.any(Function)));
    await waitFor(() => expect(h.intelGet).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(h.filesList).toHaveBeenCalledTimes(1));
    return h.events.mock.calls.at(-1)![1] as (e: EventMsg) => void;
  }

  const event = (text: string, type: EventMsg['type'] = 'net'): EventMsg => ({
    id: `ev-${text}`,
    ts: '2026-12-02T10:05:00Z',
    runId: 'run-2',
    source: 'orchestrator',
    type,
    text,
  });

  it('reads the intel again when the run records an entity', async () => {
    const push = await openPanels();
    act(() => push(event('intel: domain acme.test')));
    await waitFor(() => expect(h.intelGet).toHaveBeenCalledTimes(2));
    expect(h.filesList).toHaveBeenCalledTimes(1);
  });

  it('reads the files again when the run saves a file', async () => {
    const push = await openPanels();
    act(() => push(event('saved file dump.sql (2048 bytes)')));
    await waitFor(() => expect(h.filesList).toHaveBeenCalledTimes(2));
    expect(h.intelGet).toHaveBeenCalledTimes(1);
  });

  it('does not read either again for other events', async () => {
    const push = await openPanels();
    act(() => {
      push(event('host: 10.0.0.5'));
      push(event('loot: credential admin'));
      push(event('intel: not a net event', 'thought'));
    });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(h.intelGet).toHaveBeenCalledTimes(1);
    expect(h.filesList).toHaveBeenCalledTimes(1);
  });
});
