import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  constructor(public url: string) {
    FakeSocket.all.push(this);
  }
  close() {
    this.closed = true;
    this.onclose?.();
  }
}

describe('notifications socket', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.all = [];
    vi.stubGlobal('WebSocket', FakeSocket);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('reconnects after the connection drops and keeps delivering', () => {
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const got: unknown[] = [];
    const stop = api.notifications.subscribe((n) => got.push(n));
    expect(FakeSocket.all).toHaveLength(1);
    FakeSocket.all[0]!.onclose?.();
    vi.advanceTimersByTime(1000);
    expect(FakeSocket.all).toHaveLength(2);
    FakeSocket.all[1]!.onmessage?.({ data: JSON.stringify({ id: 'ntf-q', kind: 'operator_question' }) });
    expect(got).toEqual([{ id: 'ntf-q', kind: 'operator_question' }]);
    stop();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.all).toHaveLength(2);
  });

  it('doubles reconnect delay on consecutive drops and caps it at 30000 ms', () => {
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const stop = api.notifications.subscribe(() => undefined);

    const delays = [1000, 2000, 4000, 8000, 16000, 30000, 30000];
    delays.forEach((delay, index) => {
      const before = index + 1;
      expect(FakeSocket.all).toHaveLength(before);
      FakeSocket.all[before - 1]!.onclose?.();
      vi.advanceTimersByTime(delay - 1);
      expect(FakeSocket.all).toHaveLength(before);
      vi.advanceTimersByTime(1);
      expect(FakeSocket.all).toHaveLength(before + 1);
    });

    stop();
  });

  it('resets the reconnect delay to 1000 ms after a connection opens and settles', () => {
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const stop = api.notifications.subscribe(() => undefined);

    // Grow delay: 1000 -> 2000 -> next is 4000
    FakeSocket.all[0]!.onclose?.();
    vi.advanceTimersByTime(1000);
    FakeSocket.all[1]!.onclose?.();
    vi.advanceTimersByTime(2000);
    expect(FakeSocket.all).toHaveLength(3);

    // Open and wait READY_WAIT_MS (3000 ms) so settle() resets delay to 1000 ms.
    FakeSocket.all[2]!.onopen?.();
    vi.advanceTimersByTime(3000);

    FakeSocket.all[2]!.onclose?.();
    vi.advanceTimersByTime(999);
    expect(FakeSocket.all).toHaveLength(3);
    vi.advanceTimersByTime(1);
    expect(FakeSocket.all).toHaveLength(4);

    stop();
  });

  it('ignores malformed JSON frames and keeps delivering valid ones', () => {
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const got: unknown[] = [];
    const stop = api.notifications.subscribe((n) => got.push(n));

    expect(() => {
      FakeSocket.all[0]!.onmessage?.({ data: 'not json{' });
    }).not.toThrow();
    expect(got).toEqual([]);

    FakeSocket.all[0]!.onmessage?.({ data: JSON.stringify({ id: 'ntf-1', kind: 'info' }) });
    expect(got).toEqual([{ id: 'ntf-1', kind: 'info' }]);

    stop();
  });

  it('cancels a pending reconnect when unsubscribed', () => {
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const stop = api.notifications.subscribe(() => undefined);

    FakeSocket.all[0]!.onclose?.();
    vi.advanceTimersByTime(500);
    stop();
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.all).toHaveLength(1);
  });
});
