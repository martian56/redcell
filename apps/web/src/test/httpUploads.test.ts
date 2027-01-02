import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';

function stubFetch(status = 200, body: unknown = { id: 'f-1' }) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      calls.push({ url: String(input), init });
      return new Response(JSON.stringify(body), {
        status,
        statusText: status === 413 ? 'Payload Too Large' : 'OK',
        headers: { 'content-type': 'application/json' },
      });
    }),
  );
  return calls;
}

function hasContentTypeHeader(headers: HeadersInit | undefined): boolean {
  if (!headers) return false;
  if (headers instanceof Headers) return headers.has('content-type');
  if (Array.isArray(headers)) return headers.some(([k]) => k.toLowerCase() === 'content-type');
  return Object.keys(headers).some((k) => k.toLowerCase() === 'content-type');
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('HTTP client file uploads', () => {
  it('posts a file without kind when no kind is given', async () => {
    const calls = stubFetch();
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const file = new File(['hello'], 'notes.txt', { type: 'text/plain' });

    await api.files.upload('ses-1', file);

    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe('http://x/api/v1/sessions/ses-1/files');
    expect(calls[0]!.init?.method).toBe('POST');
    expect(hasContentTypeHeader(calls[0]!.init?.headers)).toBe(false);
    const fd = calls[0]!.init?.body as FormData;
    expect(fd).toBeInstanceOf(FormData);
    expect(fd.get('file')).toBeInstanceOf(File);
    expect((fd.get('file') as File).name).toBe('notes.txt');
    expect(fd.has('kind')).toBe(false);
  });

  it('adds kind when uploading an assessment file', async () => {
    const calls = stubFetch();
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const file = new File(['binary'], 'app.apk', { type: 'application/octet-stream' });

    await api.files.upload('ses-1', file, 'assessment');

    expect(calls).toHaveLength(1);
    expect(hasContentTypeHeader(calls[0]!.init?.headers)).toBe(false);
    const fd = calls[0]!.init?.body as FormData;
    expect(fd).toBeInstanceOf(FormData);
    expect(fd.get('kind')).toBe('assessment');
  });

  it('attaches a file with the given name and sets voice only for voice recordings', async () => {
    const calls = stubFetch();
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const blob = new Blob(['data'], { type: 'image/png' });

    await api.files.attach('ses-1', blob, 'shot.png');
    await api.files.attach('ses-1', blob, 'clip.webm', { voice: true });

    expect(calls).toHaveLength(2);
    expect(calls[0]!.url).toBe('http://x/api/v1/sessions/ses-1/attachments');
    expect(hasContentTypeHeader(calls[0]!.init?.headers)).toBe(false);
    const plain = calls[0]!.init?.body as FormData;
    expect((plain.get('file') as File).name).toBe('shot.png');
    expect(plain.has('voice')).toBe(false);

    expect(hasContentTypeHeader(calls[1]!.init?.headers)).toBe(false);
    const voice = calls[1]!.init?.body as FormData;
    expect((voice.get('file') as File).name).toBe('clip.webm');
    expect(voice.get('voice')).toBe('true');
  });

  it('rejects with status and detail on a 413 response from attach', async () => {
    stubFetch(413, { detail: 'Too big.' });
    const api = createHttpClient('http://x/api/v1', 'ws://x/ws');
    const blob = new Blob(['huge'], { type: 'application/octet-stream' });

    await expect(api.files.attach('ses-1', blob, 'huge.bin')).rejects.toMatchObject({
      status: 413,
      detail: 'Too big.',
    });
  });
});
