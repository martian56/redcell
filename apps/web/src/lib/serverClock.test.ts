import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const T0 = Date.UTC(2026, 11, 30, 9);

async function clock() {
  vi.resetModules();
  const { createHttpClient, serverNow } = await import('@redcell/api-client');
  const answer = async (date: string | null, tookMs = 0) => {
    vi.stubGlobal('fetch', vi.fn(async () => {
      vi.setSystemTime(Date.now() + tookMs);
      return new Response(null, { status: 204, headers: date ? { date } : {} });
    }));
    await createHttpClient('http://api', 'ws://api').auth.logout();
  };
  return { answer, serverNow };
}

const utc = (ms: number) => new Date(ms).toUTCString();

describe('serverNow', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(T0);
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('is the browser clock until an answer shows a difference', async () => {
    const { answer, serverNow } = await clock();
    expect(serverNow()).toBe(T0);
    await answer(null);
    expect(serverNow()).toBe(T0);
    vi.setSystemTime(T0 + 900);
    await answer(utc(T0));
    expect(serverNow()).toBe(T0 + 900);
  });

  it('does not take a slow answer for a clock difference', async () => {
    const { answer, serverNow } = await clock();
    await answer(utc(T0), 20_000);
    expect(serverNow()).toBe(T0 + 20_000);
  });

  it('stays steady while answers land on different parts of a second', async () => {
    const { answer, serverNow } = await clock();
    const skew = 120_000;
    await answer(utc(T0 + skew));
    const first = serverNow() - Date.now();
    expect(first).toBe(skew);
    for (const ms of [300, 1_100, 1_950, 2_400]) {
      vi.setSystemTime(T0 + ms);
      await answer(utc(T0 + skew + ms));
      expect(serverNow() - Date.now()).toBe(first);
    }
  });

  it('follows the computer clock when it is corrected', async () => {
    const { answer, serverNow } = await clock();
    await answer(utc(T0 + 120_000));
    expect(serverNow()).toBe(T0 + 120_000);
    vi.setSystemTime(T0 + 120_000);
    await answer(utc(T0 + 120_000));
    expect(Math.abs(serverNow() - (T0 + 120_000))).toBeLessThanOrEqual(1_000);
  });
});
