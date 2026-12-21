import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { sessionId: 'ses-1', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Recon' };
  const runs = [
    { ...base, id: 'run-2', name: 'Retest', status: 'running', startedAt: '2026-12-02T10:00:00Z' },
    { ...base, id: 'run-1', name: 'Full assessment', status: 'completed', startedAt: '2026-12-01T09:00:00Z' },
  ] as Run[];
  const chat = vi.fn((_runId: string, _fn: unknown) => () => undefined);
  const events = vi.fn((_runId: string, _fn: unknown) => () => undefined);
  const notifications = vi.fn((_fn: unknown) => () => undefined);
  return {
    runs,
    chat,
    notifications,
    api: {
      chat: { subscribe: chat },
      events: { subscribe: events },
      notifications: { subscribe: notifications },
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
import { useUI } from '@/store/ui';
import { LiveNotifier } from './LiveNotifier';

describe('LiveNotifier', () => {
  afterEach(() => useUI.setState({ activeRunId: null, activeSessionId: null }));

  it('keeps listening to the live run while an earlier run is on screen', async () => {
    useUI.setState({ activeRunId: 'run-1', activeSessionId: 'ses-1' });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <LiveNotifier />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(h.chat).toHaveBeenLastCalledWith('run-2', expect.any(Function)));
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
});
