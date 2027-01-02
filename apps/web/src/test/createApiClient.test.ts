import { describe, expect, it } from 'vitest';
import { createApiClient } from '@redcell/api-client';

const http = (wsUrl: string) => createApiClient({ mode: 'http', baseUrl: '/api/v1', wsUrl });

describe('createApiClient', () => {
  it('needs both addresses in http mode', () => {
    const message = 'http api mode requires baseUrl and wsUrl';
    expect(() => createApiClient({ mode: 'http' })).toThrow(message);
    expect(() => createApiClient({ mode: 'http', baseUrl: '/api/v1' })).toThrow(message);
  });

  it('returns a client with the demo sessions in mock mode', async () => {
    const sessions = await createApiClient({ mode: 'mock' }).sessions.list();
    expect(sessions.map((s) => s.id)).toContain('ses-acme');
  });

  it('completes a relative WebSocket address with the host of the page', () => {
    const expected = `ws://${window.location.host}/ws/browser/s`;
    expect(http('/ws').browser.vncUrl('s')).toBe(expected);
    expect(http('ws').browser.vncUrl('s')).toBe(expected);
  });

  it('keeps a full WebSocket address', () => {
    expect(http('wss://red.example/ws').browser.vncUrl('s')).toBe('wss://red.example/ws/browser/s');
  });
});
