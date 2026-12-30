import { afterEach, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

class FakeSocket {
  static instances: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code?: number }) => void) | null = null;
  closed = false;
  constructor(public url: string) {
    FakeSocket.instances.push(this);
  }
  close() {
    this.closed = true;
  }
}

afterEach(() => {
  FakeSocket.instances.length = 0;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('sends the claim and gives up on a control request that gets no answer', async () => {
  const timeout = new AbortController();
  const limit = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(timeout.signal);
  const fetchMock = vi.fn(
    (_url: string, init: RequestInit) =>
      new Promise((_resolve, reject) => init.signal?.addEventListener('abort', () => reject(new Error('timed out')))),
  );
  vi.stubGlobal('fetch', fetchMock);
  const request = createHttpClient('http://x', 'ws://x').browser.control('ses-1', 'agent', { claim: 'a', ifHeld: true });
  timeout.abort();
  await expect(request).rejects.toThrow('timed out');
  expect(limit).toHaveBeenCalledWith(10_000);
  const init = fetchMock.mock.calls[0]?.[1];
  expect(init?.keepalive).toBe(true);
  expect(JSON.parse(String(init?.body))).toEqual({ owner: 'agent', claim: 'a', ifHeld: true });
});

it('subscribes to live browser control updates and reconnects unless unauthorized or missing', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('WebSocket', FakeSocket);
  const got: unknown[] = [];
  const unsub = createHttpClient('http://x/api/v1', 'ws://x/api/v1/ws').browser.subscribe('ses-1', (state) => {
    got.push(state);
  });

  expect(FakeSocket.instances).toHaveLength(1);
  expect(FakeSocket.instances[0]?.url).toBe('ws://x/api/v1/ws/browser/ses-1/control');

  FakeSocket.instances[0]?.onopen?.();
  FakeSocket.instances[0]?.onmessage?.({ data: '{"owner":"operator","claim":"c1"}' });
  FakeSocket.instances[0]?.onmessage?.({ data: '{"owner":"operator","claim":"c2","rev":3}' });
  FakeSocket.instances[0]?.onmessage?.({ data: '{"owner":"agent","claim":null,"rev":"bad"}' });
  FakeSocket.instances[0]?.onmessage?.({ data: 'not-json' });
  expect(got).toEqual([
    { owner: 'operator', claim: 'c1' },
    { owner: 'operator', claim: 'c2', rev: 3 },
    { owner: 'agent', claim: null },
  ]);

  FakeSocket.instances[0]?.onclose?.({ code: 1006 });
  await vi.advanceTimersByTimeAsync(1000);
  expect(FakeSocket.instances).toHaveLength(2);

  FakeSocket.instances[1]?.onclose?.({ code: 4401 });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(FakeSocket.instances).toHaveLength(2);

  unsub();
  expect(FakeSocket.instances[1]?.closed).toBe(true);
});
