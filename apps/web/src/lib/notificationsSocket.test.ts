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
});
