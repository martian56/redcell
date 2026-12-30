import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

function answer(status: number, headers: Record<string, string> = {}) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'no' }), { status, headers })));
  return createHttpClient('http://x/api/v1', 'ws://x/ws');
}

describe('errors from the http client', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('carry the wait time the server asks for', async () => {
    const api = answer(429, { 'retry-after': '42' });
    await expect(api.auth.login('admin', 'x')).rejects.toMatchObject({ status: 429, detail: 'no', retryAfter: 42 });
  });

  it('leave the wait time out when there is none or it is not a number of seconds', async () => {
    const plain = await answer(429).auth.login('admin', 'x').catch((e: unknown) => e);
    expect(plain).not.toHaveProperty('retryAfter');
    const dated = await answer(503, { 'retry-after': 'Wed, 21 Oct 2026 07:28:00 GMT' })
      .auth.login('admin', 'x')
      .catch((e: unknown) => e);
    expect(dated).not.toHaveProperty('retryAfter');
  });
});
