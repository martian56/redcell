import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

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
  last().onmessage?.(SUBSCRIBED);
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
  expect(link).toEqual([false]);
  last().onmessage?.(SUBSCRIBED);
  expect(link).toEqual([false, true]);
  expect(last().url).toBe('ws://x/ws/chat/run-1?ready=1');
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

it('reports a reconnect after a short wait when the server never says it is subscribed', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const link: boolean[] = [];
  const stop = api.chat.subscribe('run-1', () => undefined, (up) => link.push(up));
  last().onclose?.();
  vi.advanceTimersByTime(1000);
  last().onopen?.();
  vi.advanceTimersByTime(2999);
  expect(link).toEqual([false]);
  vi.advanceTimersByTime(1);
  expect(link).toEqual([false, true]);
  last().onmessage?.(SUBSCRIBED);
  expect(link).toEqual([false, true, true]);
  stop();
});

it('reports the first connection of a terminal before its first output', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const seen: unknown[] = [];
  const stop = api.shellIO.subscribe('sh-1', (chunk) => seen.push(chunk), (up) => seen.push(up));
  last().onopen?.();
  expect(seen).toEqual([]);
  last().onmessage?.({ data: 'plain output' });
  expect(seen).toEqual([true, 'plain output']);
  stop();
});

it('reconnects open sockets on demand without reporting a drop and catches up once subscribed', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const link: boolean[] = [];
  const stop = api.chat.subscribe('run-1', () => undefined, (up) => link.push(up));
  last().onopen?.();
  last().onmessage?.(SUBSCRIBED);
  expect(link).toEqual([]);

  api.reconnectLive?.();
  expect(FakeSocket.all).toHaveLength(2);
  expect(link).toEqual([]);

  last().onopen?.();
  last().onmessage?.(SUBSCRIBED);
  expect(link).toEqual([true]);

  stop();
  api.reconnectLive?.();
  expect(FakeSocket.all).toHaveLength(2);
});

it('reconnects immediately when a socket is waiting to retry', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const link: boolean[] = [];
  const stop = api.chat.subscribe('run-1', () => undefined, (up) => link.push(up));
  last().onclose?.();
  expect(link).toEqual([false]);

  api.reconnectLive?.();
  expect(FakeSocket.all).toHaveLength(2);

  last().onopen?.();
  last().onmessage?.(SUBSCRIBED);
  expect(link).toEqual([false, true]);
  stop();
});
