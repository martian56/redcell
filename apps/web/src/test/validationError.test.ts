import { afterEach, describe, expect, it, vi } from 'vitest';
import { createHttpClient } from '@redcell/api-client';
import { errorDetail } from '@/lib/errors';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('HTTP 422 validation error detail', () => {
  it('joins FastAPI validation error msg list into errorDetail', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: [
              { loc: ['body', 'title'], msg: 'Field required' },
              { loc: ['body', 'cvss'], msg: 'Input should be <= 10' },
            ],
          }),
          { status: 422, headers: { 'content-type': 'application/json' } },
        ),
      ),
    );

    const client = createHttpClient('http://localhost:8000/api/v1', 'ws://localhost:8000/ws');
    const err = await client.findings
      .create('ses-acme', {
        title: '',
        severity: 'high',
        cvss: 8.0,
        location: '/login',
      })
      .catch((e: unknown) => e);

    const message = errorDetail(err);
    expect(message).toContain('Field required');
    expect(message).toContain('Input should be <= 10');
  });

  it('preserves string detail as before', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        new Response(JSON.stringify({ detail: 'Finding not found' }), {
          status: 404,
          headers: { 'content-type': 'application/json' },
        }),
      ),
    );

    const client = createHttpClient('http://localhost:8000/api/v1', 'ws://localhost:8000/ws');
    const err = await client.findings.get('missing').catch((e: unknown) => e);
    expect(errorDetail(err)).toBe('Finding not found');
  });
});
