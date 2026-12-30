import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

function answer(status: number) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status })));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe('a request the server no longer accepts the login for', () => {
  const onUnauthorized = vi.fn();
  const api = createHttpClient('http://x/api/v1', 'ws://x/ws', { onUnauthorized });

  beforeEach(() => onUnauthorized.mockClear());

  it.each([
    ['a read', () => api.findings.list('s')],
    ['an action', () => api.runs.stop('r')],
    ['an upload', () => api.files.upload('s', new File(['x'], 'x.txt'))],
    ['an attachment', () => api.files.attach('s', new File(['x'], 'x.txt'), 'x.txt')],
    ['speech', () => api.chat.speech('m')],
  ])('reports %s', async (_name, request) => {
    answer(401);
    await expect(request()).rejects.toThrow();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('stays quiet for a wrong password and for other errors', async () => {
    answer(401);
    await expect(api.auth.login('admin', 'x')).rejects.toThrow();
    answer(403);
    await expect(api.findings.list('s')).rejects.toThrow();
    answer(503);
    await expect(api.findings.list('s')).rejects.toThrow();
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('ignores a late answer to a request sent before the latest login', async () => {
    const answers: ((r: Response) => void)[] = [];
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((yes) => answers.push(yes))));
    const early = api.findings.list('s');
    const login = api.auth.login('admin', 'x');
    answers[1]!(new Response('{}', { status: 200 }));
    await login;
    answers[0]!(new Response('{}', { status: 401 }));
    await expect(early).rejects.toThrow();
    expect(onUnauthorized).not.toHaveBeenCalled();

    const later = api.findings.list('s');
    answers[2]!(new Response('{}', { status: 401 }));
    await expect(later).rejects.toThrow();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });
});

describe('the console client', () => {
  it('signs the user out when the login has expired', async () => {
    vi.resetModules();
    vi.stubEnv('VITE_API_MODE', 'http');
    vi.stubEnv('VITE_API_BASE_URL', 'http://x/api/v1');
    vi.stubEnv('VITE_WS_URL', 'ws://x/ws');
    const { apiClient } = await import('./api');
    const { useSession } = await import('@/store/session');
    useSession.setState({ authed: true });
    answer(503);
    await expect(apiClient.findings.list('s')).rejects.toThrow();
    expect(useSession.getState().authed).toBe(true);
    answer(401);
    await expect(apiClient.findings.list('s')).rejects.toThrow();
    expect(useSession.getState().authed).toBe(false);
  });
});
