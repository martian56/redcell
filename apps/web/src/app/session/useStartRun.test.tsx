import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useUI } from '@/store/ui';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { useStartRun } from './useStartRun';

function renderUseStartRun(sessionId: string | null) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={['/sessions/start']}>
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    </MemoryRouter>
  );
  return renderHook(
    () => ({
      ...useStartRun(sessionId),
      location: useLocation(),
    }),
    { wrapper },
  );
}

describe('useStartRun', () => {
  beforeEach(() => {
    h.client = createMockClient();
    useUI.setState({ activeRunId: null });
    useToasts.setState({ toasts: [] });
  });

  it('sets the active run and opens /sessions/s1?run=r9 on success', async () => {
    const startSpy = vi.spyOn(h.client.sessions, 'start').mockResolvedValue({
      session: { id: 's1' },
      run: { id: 'r9' },
    } as Awaited<ReturnType<ApiClient['sessions']['start']>>);

    const { result } = renderUseStartRun('s1');
    let ok = false;
    await act(async () => {
      ok = await result.current.start();
    });

    expect(ok).toBe(true);
    expect(startSpy).toHaveBeenCalledWith('s1');
    expect(useUI.getState().activeRunId).toBe('r9');
    expect(`${result.current.location.pathname}${result.current.location.search}`).toBe('/sessions/s1?run=r9');
  });

  it('shows the server reason and returns false when starting fails with a detail', async () => {
    vi.spyOn(h.client.sessions, 'start').mockRejectedValue(
      Object.assign(new Error('400 Bad Request'), { status: 400, detail: 'Target scope is empty.' }),
    );

    const { result } = renderUseStartRun('s1');
    let ok = true;
    await act(async () => {
      ok = await result.current.start();
    });

    expect(ok).toBe(false);
    expect(useToasts.getState().toasts).toContainEqual(
      expect.objectContaining({ title: 'Target scope is empty.', tone: 'error' }),
    );
  });

  it('falls back to the generic message when the error has no detail', async () => {
    vi.spyOn(h.client.sessions, 'start').mockRejectedValue(new Error('network'));

    const { result } = renderUseStartRun('s1');
    let ok = true;
    await act(async () => {
      ok = await result.current.start();
    });

    expect(ok).toBe(false);
    expect(useToasts.getState().toasts).toContainEqual(
      expect.objectContaining({ title: 'The run could not start.', tone: 'error' }),
    );
  });

  it('returns false without calling sessions.start when there is no session id', async () => {
    const startSpy = vi.spyOn(h.client.sessions, 'start');

    const { result } = renderUseStartRun(null);
    let ok = true;
    await act(async () => {
      ok = await result.current.start();
    });

    expect(ok).toBe(false);
    expect(startSpy).not.toHaveBeenCalled();
  });
});
