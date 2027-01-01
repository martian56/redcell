import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen } from '@testing-library/react';
import { createHttpClient, type ApiClient, type ChatMessage, type HealthStatus } from '@redcell/api-client';

const h = vi.hoisted(() => ({ api: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { LiveUpdatesNotice } from './LiveUpdatesNotice';
import { useSessionChat } from '@/features/hooks';

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.all.push(this);
  }
  close() {
    this.onclose?.();
  }
}

const SUBSCRIBED = { data: new Blob(['{"type":"subscribed"}']) };
const OK: HealthStatus = { status: 'ok', checks: { db: 'ok', redis: 'ok', storage: 'ok' } };
const REDIS_DOWN: HealthStatus = { status: 'degraded', checks: { db: 'ok', redis: 'down', storage: 'ok' } };
const STORAGE_DOWN: HealthStatus = { status: 'degraded', checks: { db: 'ok', redis: 'ok', storage: 'down' } };

const message = (id: string, ts: string): ChatMessage => ({
  id,
  runId: 'run-1',
  role: 'assistant',
  text: id,
  ts,
});

const jsonResponse = (body: unknown) =>
  new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } });

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.all = [];
  vi.stubGlobal('WebSocket', FakeSocket);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('stays hidden when redis is ok even if storage is down', async () => {
  const health = vi.fn<() => Promise<HealthStatus>>().mockResolvedValueOnce(OK).mockResolvedValueOnce(STORAGE_DOWN);
  const reconnectLive = vi.fn();
  h.api = { reconnectLive, system: { health } } as unknown as ApiClient;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(
    <QueryClientProvider client={qc}>
      <LiveUpdatesNotice />
    </QueryClientProvider>,
  );

  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(screen.queryByRole('status')).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(10_000));
  expect(screen.queryByRole('status')).toBeNull();
  expect(reconnectLive).not.toHaveBeenCalled();
});

it('shows while redis is down, clears on recovery, reconnects sockets, and invalidates notifications', async () => {
  const health = vi
    .fn<() => Promise<HealthStatus>>()
    .mockResolvedValueOnce(REDIS_DOWN)
    .mockRejectedValueOnce(new Error('502'))
    .mockResolvedValueOnce(OK);
  const reconnectLive = vi.fn();
  h.api = { reconnectLive, system: { health } } as unknown as ApiClient;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(qc, 'invalidateQueries');

  render(
    <QueryClientProvider client={qc}>
      <LiveUpdatesNotice />
    </QueryClientProvider>,
  );

  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(screen.getByRole('status')).toHaveTextContent(
    'Live updates are degraded. Redis is unreachable, so new events may not appear until it recovers.',
  );
  expect(reconnectLive).not.toHaveBeenCalled();

  await act(() => vi.advanceTimersByTimeAsync(3_000));
  expect(screen.getByRole('status')).toBeInTheDocument();
  expect(reconnectLive).not.toHaveBeenCalled();

  await act(() => vi.advanceTimersByTimeAsync(3_000));
  expect(screen.queryByRole('status')).toBeNull();
  expect(reconnectLive).toHaveBeenCalledTimes(1);
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['notifications'] });
});

it('reconnects the chat socket and refetches missed messages when redis recovers', async () => {
  let healthState: HealthStatus = REDIS_DOWN;
  let chatHistory: ChatMessage[] = [message('before-gap', '2026-12-01T09:00:00Z')];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith('/health')) return jsonResponse(healthState);
    if (url.endsWith('/sessions/ses-1/chat') || url.endsWith('/runs/run-1/chat')) return jsonResponse(chatHistory);
    return jsonResponse([]);
  });
  vi.stubGlobal('fetch', fetchMock);
  h.api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  function Console() {
    const { messages } = useSessionChat('ses-1', 'run-1');
    return (
      <div>
        <LiveUpdatesNotice />
        {messages.map((m) => (
          <p key={m.id}>{m.text}</p>
        ))}
      </div>
    );
  }

  render(
    <QueryClientProvider client={qc}>
      <Console />
    </QueryClientProvider>,
  );

  await act(() => vi.advanceTimersByTimeAsync(10));
  FakeSocket.all[0]!.onopen?.();
  FakeSocket.all[0]!.onmessage?.(SUBSCRIBED);
  expect(screen.getByRole('status')).toBeInTheDocument();
  expect(screen.getByText('before-gap')).toBeInTheDocument();

  chatHistory = [...chatHistory, message('during-gap', '2026-12-01T09:01:00Z')];
  healthState = OK;
  await act(() => vi.advanceTimersByTimeAsync(3_000));
  expect(screen.queryByRole('status')).toBeNull();
  expect(FakeSocket.all).toHaveLength(2);

  FakeSocket.all[1]!.onopen?.();
  FakeSocket.all[1]!.onmessage?.(SUBSCRIBED);
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(screen.getByText('during-gap')).toBeInTheDocument();
  expect(screen.getAllByText('before-gap')).toHaveLength(1);
});
