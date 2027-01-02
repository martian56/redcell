import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

function stubFetch() {
  const urls: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL | Request) => {
      urls.push(String(input));
      return new Response('[]', { status: 200, headers: { 'content-type': 'application/json' } });
    }),
  );
  return urls;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('query strings of the HTTP client', () => {
  const api = createHttpClient('/api/v1', 'ws://x/ws');

  it('has no question mark without parameters', async () => {
    const urls = stubFetch();
    await api.notifications.list();
    expect(urls).toEqual(['/api/v1/notifications']);
  });

  it('leaves out empty and undefined values', async () => {
    const urls = stubFetch();
    await api.memory.knowledge({ q: '', limit: undefined });
    expect(urls).toEqual(['/api/v1/memory/knowledge']);
  });

  it('sends false and 0', async () => {
    const urls = stubFetch();
    await api.notifications.list({ unread: false, limit: 0 });
    expect(urls).toEqual(['/api/v1/notifications?unread=false&limit=0']);
  });

  it('encodes spaces and special characters', async () => {
    const urls = stubFetch();
    await api.memory.knowledge({ q: 'a b&c' });
    expect(urls).toEqual(['/api/v1/memory/knowledge?q=a+b%26c']);
  });
});
