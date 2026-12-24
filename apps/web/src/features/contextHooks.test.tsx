import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Agent, EventMsg, RunContext } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { useAgentActivity, useCompactContext } from './contextHooks';

const agent: Agent = {
  id: 'ag-1', runId: 'r', name: 'recon', role: 'executor', status: 'running', action: '', calls: 0,
};

const event = (n: number, agentId: string | null = 'ag-1'): EventMsg => ({
  id: `e${n}`, ts: new Date(Date.UTC(2026, 0, 1) + n * 1000).toISOString(), runId: 'r', source: 'recon', agentId,
  type: 'steer', text: `event ${n}`,
});

function activity(stored: EventMsg[], limit = 150) {
  let push: (e: EventMsg) => void = () => undefined;
  const events = {
    subscribe: (_: string, cb: (e: EventMsg) => void) => {
      push = cb;
      return () => undefined;
    },
    history: vi.fn(async (_: string, q: { limit: number }) => [...stored].reverse().slice(0, q.limit)),
  };
  h.client = { events, runs: { decisions: async () => [] } };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  const view = renderHook(() => useAgentActivity(agent, limit), { wrapper });
  return { ...view, history: events.history, live: (e: EventMsg) => act(() => push(e)), store: (e: EventMsg) => stored.push(e) };
}

describe('the activity of one agent', () => {
  it('leaves out live events of another agent with the same name', async () => {
    const view = activity([]);
    await waitFor(() => expect(view.result.current.loading).toBe(false));
    view.live(event(1));
    view.live(event(2, 'ag-2'));
    expect(view.result.current.events.map((e) => e.id)).toEqual(['e1']);
  });
});

describe('a long activity', () => {
  it('keeps every event since the history was read', async () => {
    const view = activity([]);
    await waitFor(() => expect(view.result.current.loading).toBe(false));
    for (let n = 1; n <= 151; n += 1) view.live(event(n));
    expect(view.result.current.events).toHaveLength(151);
  });

  it('hands old live events over to the stored history', async () => {
    const view = activity([]);
    await waitFor(() => expect(view.result.current.loading).toBe(false));
    for (let n = 1; n <= 160; n += 1) {
      view.store(event(n));
      view.live(event(n));
    }
    await waitFor(() => expect(view.result.current.events.map((e) => e.id)).not.toContain('e1'));
    expect(view.history.mock.calls.length).toBeGreaterThan(1);
    expect(view.result.current.events.map((e) => e.id)).toContain('e160');
  });
});

describe('earlier activity', () => {
  it('can be loaded when only the events fill a page', async () => {
    const view = activity(Array.from({ length: 200 }, (_, i) => event(i)));
    await waitFor(() => expect(view.result.current.more).toBe(true));
  });

  it('is not offered past the most that can be read', async () => {
    const view = activity(Array.from({ length: 1000 }, (_, i) => event(i)), 1000);
    await waitFor(() => expect(view.result.current.events).toHaveLength(1000));
    expect(view.result.current.more).toBe(false);
  });
});

describe('asking for a compaction', () => {
  it('does not show one that is already done as still waiting', async () => {
    const context = { runId: 'r', agent: null, autoCompact: true, compactAtTokens: null, pending: false };
    h.client = { runs: { compact: async () => ({ status: 'next_step' }), context: async () => context } };
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(['context', 'r'], context);
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
    const { result } = renderHook(() => useCompactContext('r'), { wrapper });
    await act(() => result.current.mutateAsync(undefined));
    expect(qc.getQueryData<RunContext>(['context', 'r'])?.pending).toBe(false);
  });
});
