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
  return {
    runs,
    chat,
    api: {
      chat: { subscribe: chat },
      events: { subscribe: events },
      notifications: { subscribe: vi.fn(() => () => undefined) },
      runs: { list: vi.fn(async () => runs), get: vi.fn(async (id: string) => runs.find((r) => r.id === id)) },
    },
  };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/lib/notify', () => ({ browserNotify: vi.fn(), requestNotifyPermission: vi.fn(async () => undefined) }));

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
});
