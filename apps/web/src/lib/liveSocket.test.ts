import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

class FakeSocket {
  static all: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.all.push(this);
  }
  close() {
    this.onclose?.();
  }
}

const last = () => FakeSocket.all[FakeSocket.all.length - 1]!;

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.all = [];
  vi.stubGlobal('WebSocket', FakeSocket);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('reconnects with a growing wait and tells when the connection is down and back', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const got: unknown[] = [];
  const link: boolean[] = [];
  const stop = api.chat.subscribe('run-1', (m) => got.push(m), (up) => link.push(up));
  last().onopen?.();
  expect(link).toEqual([]);

  last().onclose?.();
  expect(link).toEqual([false]);
  vi.advanceTimersByTime(1000);
  expect(FakeSocket.all).toHaveLength(2);
  last().onclose?.();
  vi.advanceTimersByTime(1000);
  expect(FakeSocket.all).toHaveLength(2);
  vi.advanceTimersByTime(1000);
  expect(FakeSocket.all).toHaveLength(3);
  expect(link).toEqual([false]);

  last().onopen?.();
  expect(link).toEqual([false, true]);
  expect(last().url).toBe('ws://x/ws/chat/run-1');
  last().onmessage?.({ data: '{"id":"msg-1"}' });
  expect(got).toEqual([{ id: 'msg-1' }]);

  stop();
  vi.advanceTimersByTime(60_000);
  expect(FakeSocket.all).toHaveLength(3);
  expect(link).toEqual([false, true]);
});

it('stops trying once nobody listens any more', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const stop = api.shellIO.subscribe('sh-1', () => undefined);
  last().onclose?.();
  stop();
  vi.advanceTimersByTime(60_000);
  expect(FakeSocket.all).toHaveLength(1);
});
