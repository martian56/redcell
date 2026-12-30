import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { createHttpClient, type Run } from '@redcell/api-client';
import { useElapsed } from './hooks';

const T0 = Date.UTC(2026, 11, 21, 9);
const at = (sec: number) => new Date(T0 + sec * 1000).toISOString();

const run = (patch: Partial<Run>): Run => ({
  id: 'run-1', sessionId: 'ses-1', name: 'r', status: 'running', phase: 'Recon', startedAt: at(0),
  elapsedSec: 0, activeSince: null, tokens: 0, costUsd: 0, model: 'm', ...patch,
});

async function answerWithDate(serverMs: number) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(null, { status: 204, headers: { date: new Date(serverMs).toUTCString() } })),
  );
  await createHttpClient('http://api', 'ws://api').auth.logout();
}

describe('useElapsed', () => {
  beforeEach(async () => {
    vi.useFakeTimers();
    // The clock difference outlives a test. These two answers together only allow zero.
    for (const browserMs of [T0 + 1000, T0]) {
      vi.setSystemTime(browserMs);
      await answerWithDate(T0);
    }
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('shows active time only through stop, resume and pause', () => {
    const { result, rerender } = renderHook(({ r }: { r: Run }) => useElapsed(r), {
      initialProps: { r: run({ activeSince: at(0) }) },
    });
    act(() => { vi.advanceTimersByTime(60_000); });
    expect(result.current).toBe(60);

    rerender({ r: run({ status: 'stopped', elapsedSec: 60 }) });
    act(() => { vi.advanceTimersByTime(480_000); });
    expect(result.current).toBe(60);

    rerender({ r: run({ elapsedSec: 60, activeSince: at(540) }) });
    expect(result.current).toBe(60);
    act(() => { vi.advanceTimersByTime(5_000); });
    expect(result.current).toBe(65);

    rerender({ r: run({ status: 'paused', elapsedSec: 65 }) });
    expect(result.current).toBe(65);
  });

  it('is zero without a run and never negative when the clocks differ', () => {
    expect(renderHook(() => useElapsed(undefined)).result.current).toBe(0);
    expect(renderHook(() => useElapsed(run({ activeSince: at(30) }))).result.current).toBe(0);
  });

  it('stops counting while waiting for operator approval', () => {
    const { result, rerender } = renderHook(({ r }: { r: Run }) => useElapsed(r), {
      initialProps: { r: run({ activeSince: at(0) }) },
    });
    act(() => { vi.advanceTimersByTime(45_000); });
    expect(result.current).toBe(45);

    rerender({
      r: run({
        activeSince: at(0),
        waitingForOperator: {
          kind: 'approval',
          messageId: null,
          askedAt: at(45),
          question: '',
          eventId: 'ie-1',
          toolName: 'shell_exec',
          pendingCount: 1,
        },
      }),
    });
    act(() => { vi.advanceTimersByTime(120_000); });
    expect(result.current).toBe(45);
  });

  it.each([
    ['behind', -120],
    ['ahead', 120],
  ])('starts near zero and counts each second when the browser clock is two minutes %s', async (_, skewSec) => {
    vi.setSystemTime(T0 + skewSec * 1000);
    await answerWithDate(T0);

    const { result } = renderHook(() => useElapsed(run({ activeSince: at(0) })));
    const start = result.current;
    expect(start).toBeLessThanOrEqual(1);
    act(() => { vi.advanceTimersByTime(5_000); });
    expect(result.current).toBe(start + 5);
  });
});
