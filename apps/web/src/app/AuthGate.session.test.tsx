import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';

const me = vi.hoisted(() => vi.fn());
const api = vi.hoisted(() => ({
  auth: {
    firstRun: async () => ({ adminPasswordHint: undefined }),
    me,
    login: async () => ({}),
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => api }));

import { AuthGate, isSessionRejected, retryDelayMs } from './AuthGate';
import { useSession } from '@/store/session';

const httpError = (status: number) => Object.assign(new Error(`${status} on /auth/me`), { status });

const renderGate = () =>
  render(
    <AuthGate>
      <div>dashboard</div>
    </AuthGate>,
  );

describe('AuthGate session check', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    me.mockReset();
    useSession.setState({ authed: true });
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('ends the session when the server rejects it', async () => {
    me.mockRejectedValue(httpError(401));
    renderGate();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(useSession.getState().authed).toBe(false);
    expect(screen.getByRole('button', { name: /sign in/i })).toBeTruthy();
  });

  it('keeps the session and retries when the API is unreachable', async () => {
    me.mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockRejectedValueOnce(httpError(503))
      .mockResolvedValue({});
    renderGate();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(useSession.getState().authed).toBe(true);
    expect(screen.queryByRole('button', { name: /sign in/i })).toBeNull();
    expect(screen.queryByText('dashboard')).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(retryDelayMs(0));
    });
    expect(me).toHaveBeenCalledTimes(2);
    expect(useSession.getState().authed).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(retryDelayMs(1));
    });
    expect(me).toHaveBeenCalledTimes(3);
    expect(screen.getByText('dashboard')).toBeTruthy();
  });

  it('stops retrying after unmount', async () => {
    me.mockRejectedValue(new TypeError('Failed to fetch'));
    const view = renderGate();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    view.unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(me).toHaveBeenCalledTimes(1);
  });
});

describe('session check helpers', () => {
  it('treats only 401 and 403 as a rejected session', () => {
    expect(isSessionRejected(httpError(401))).toBe(true);
    expect(isSessionRejected(httpError(403))).toBe(true);
    expect(isSessionRejected(httpError(500))).toBe(false);
    expect(isSessionRejected(new TypeError('Failed to fetch'))).toBe(false);
    expect(isSessionRejected(undefined)).toBe(false);
  });

  it('backs off up to eight seconds', () => {
    expect([0, 1, 2, 3, 4, 9].map(retryDelayMs)).toEqual([1000, 2000, 4000, 8000, 8000, 8000]);
  });
});
