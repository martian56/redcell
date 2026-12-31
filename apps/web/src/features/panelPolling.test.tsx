import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Run, RunStatus } from '@redcell/api-client';
import { useFindings } from './hooks';

const h = vi.hoisted(() => ({
  status: 'running' as string,
  api: {
    runs: { list: vi.fn() },
    findings: { list: vi.fn(async () => []) },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

function open(status: RunStatus) {
  h.status = status;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  renderHook(() => [useFindings('ses-1'), useFindings('ses-1')], {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    ),
  });
}

const calls = () => h.api.findings.list.mock.calls.length;

describe('panel polling', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    h.api.findings.list.mockClear();
    h.api.runs.list.mockImplementation(async () => [{ id: 'run-1', sessionId: 'ses-1', status: h.status } as Run]);
  });
  afterEach(() => vi.useRealTimers());

  it('polls often while a run is live', async () => {
    open('running');
    await pass(100);
    const before = calls();
    await pass(10_000);
    expect(calls()).toBe(before + 4);
  });

  it('slows down when the run has already ended', async () => {
    open('completed');
    await pass(100);
    const before = calls();
    await pass(20_000);
    expect(calls()).toBe(before);
    await pass(15_000);
    expect(calls()).toBe(before + 1);
  });

  it('polls often again when a new or continued run starts', async () => {
    open('completed');
    await pass(100);
    h.status = 'running';
    await pass(10_000);
    const before = calls();
    await pass(10_000);
    expect(calls()).toBeGreaterThanOrEqual(before + 3);
  });

  it('loads again after a request that was still open when the run ended', async () => {
    open('running');
    await pass(9_000);
    const whileLive = calls();
    let release = () => {};
    h.api.findings.list.mockImplementationOnce(
      () => new Promise<never[]>((resolve) => {
        release = () => resolve([]);
      }),
    );
    h.status = 'completed';
    await pass(1_100);
    expect(calls()).toBe(whileLive + 1);
    release();
    await pass(100);
    expect(calls()).toBe(whileLive + 2);
  });

  it('loads once more when the run ends, then slows down', async () => {
    open('running');
    await pass(9_000);
    const whileLive = calls();
    h.status = 'completed';
    await pass(1_100);
    expect(calls()).toBe(whileLive + 2);
    await pass(20_000);
    expect(calls()).toBe(whileLive + 2);
  });
});
