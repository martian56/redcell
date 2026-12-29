import { afterEach, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

afterEach(() => {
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
