import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

const api = createHttpClient('/api/v1', 'ws://x/ws');

function answer(body: string | null, init: ResponseInit) {
  const res = new Response(body, init);
  vi.stubGlobal('fetch', vi.fn(async () => res));
  return res;
}

async function failure(): Promise<Error & { status?: number; detail?: string }> {
  return api.sessions.get('s').then(
    () => {
      throw new Error('the request did not fail');
    },
    (err) => err,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('error answers of the HTTP client', () => {
  it('passes on a detail that is text', async () => {
    answer('{"detail":"No."}', { status: 422 });
    expect(await failure()).toMatchObject({ status: 422, detail: 'No.' });
  });

  it('has no detail when a list has no messages', async () => {
    answer('{"detail":[{"loc":["body"]}]}', { status: 422 });
    const err = await failure();
    expect(err.status).toBe(422);
    expect(err.detail).toBeUndefined();
  });

  it('has no detail for an HTML body', async () => {
    answer('<html>Bad gateway</html>', { status: 502, headers: { 'content-type': 'text/html' } });
    const err = await failure();
    expect(err.status).toBe(502);
    expect(err.detail).toBeUndefined();
  });

  it('names the status and the path in the message', async () => {
    answer('{}', { status: 422, statusText: 'Bad' });
    expect((await failure()).message).toBe('422 Bad on /sessions/s');
  });
});

describe('empty answers of the HTTP client', () => {
  it('resolves to undefined for a 204 without reading the body', async () => {
    const res = answer(null, { status: 204 });
    const json = vi.spyOn(res, 'json');
    const text = vi.spyOn(res, 'text');
    await expect(api.sessions.remove('s')).resolves.toBeUndefined();
    expect(json).not.toHaveBeenCalled();
    expect(text).not.toHaveBeenCalled();
  });
});
