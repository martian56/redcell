import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

class FakeSocket {
  static last: FakeSocket;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  constructor(public url: string) {
    FakeSocket.last = this;
  }
  close() {}
}

beforeEach(() => vi.stubGlobal('WebSocket', FakeSocket));
afterEach(() => vi.unstubAllGlobals());

it('hands terminal output over exactly as it arrived, also when it is valid JSON', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const got: unknown[] = [];
  api.shellIO.subscribe('sh-1', (chunk) => got.push(chunk));
  expect(FakeSocket.last.url).toBe('ws://x/ws/shell/sh-1?ready=1');
  const frames = ['{"type":"subscribed"}', '{"admin":true}', '[1,2]', '"token"', '200\r\n', 'null', 'plain text\r\n'];
  for (const data of frames) FakeSocket.last.onmessage?.({ data });
  expect(got).toEqual(frames);
});

it('still parses the messages of the other channels', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const got: unknown[] = [];
  api.chat.subscribe('run-1', (m) => got.push(m));
  FakeSocket.last.onmessage?.({ data: '{"id":"msg-1"}' });
  expect(got).toEqual([{ id: 'msg-1' }]);
});

it('reads the position and stream of each chunk once the server says it is subscribed', () => {
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
  const got: unknown[] = [];
  api.shellIO.subscribe('sh-1', (chunk, end, stream) => got.push([chunk, end, stream]));
  FakeSocket.last.onmessage?.({ data: new Blob(['{"type":"subscribed"}']) });
  FakeSocket.last.onmessage?.({ data: '{"data": "id\\r\\n", "end": 104, "stream": "s1"}' });
  FakeSocket.last.onmessage?.({ data: '{"data": "x", "end": null, "stream": null}' });
  expect(got).toEqual([
    ['id\r\n', 104, 's1'],
    ['x', undefined, undefined],
  ]);
});
