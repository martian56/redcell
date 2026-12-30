import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';

const me = vi.hoisted(() => vi.fn());
const login = vi.hoisted(() => vi.fn());
const api = vi.hoisted(() => ({
  auth: {
    firstRun: async () => ({ adminPasswordHint: undefined }),
    me,
    login,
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
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.queryByText('dashboard')).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(retryDelayMs(0));
    });
    expect(me).toHaveBeenCalledTimes(2);
    expect(useSession.getState().authed).toBe(true);
    expect(screen.getByRole('status').textContent).toMatch(/could not reach the server/i);
    expect(screen.getByRole('button', { name: /try now/i })).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(retryDelayMs(1));
    });
    expect(me).toHaveBeenCalledTimes(3);
    expect(screen.getByText('dashboard')).toBeTruthy();
  });

  it('lets the user retry immediately with Try now', async () => {
    me.mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValue({});
    renderGate();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(retryDelayMs(0));
    });
    expect(me).toHaveBeenCalledTimes(2);
    expect(screen.getByRole('status').textContent).toMatch(/could not reach the server/i);

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /try now/i }));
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

describe('a refused sign in', () => {
  beforeEach(() => {
    login.mockReset();
    useSession.setState({ authed: false });
  });

  async function attempt(err: unknown): Promise<string | null> {
    login.mockRejectedValueOnce(err);
    renderGate();
    fireEvent.click(await screen.findByRole('button', { name: /sign in/i }));
    const text = (await screen.findByRole('alert')).textContent;
    cleanup();
    return text;
  }

  it('says the password is wrong only when the server says so', async () => {
    expect(await attempt(httpError(401))).toBe('That username and password do not match.');
  });

  it('says how long to wait after too many attempts', async () => {
    expect(await attempt(Object.assign(httpError(429), { retryAfter: 42 }))).toBe(
      'Too many attempts. Try again in 42 seconds.',
    );
    expect(await attempt(Object.assign(httpError(429), { retryAfter: 1 }))).toBe(
      'Too many attempts. Try again in 1 second.',
    );
    expect(await attempt(httpError(429))).toBe('Too many attempts. Wait a minute and try again.');
  });

  it('says the server cannot be reached when it is down or restarting', async () => {
    const down = 'Could not reach the server. It may be restarting, so try again in a moment.';
    expect(await attempt(new TypeError('Failed to fetch'))).toBe(down);
    expect(await attempt(httpError(502))).toBe(down);
  });

  it('blames the server for its own errors', async () => {
    expect(await attempt(httpError(500))).toBe('The server could not sign you in. Try again in a moment.');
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
