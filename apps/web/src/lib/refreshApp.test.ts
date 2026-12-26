import { afterEach, describe, expect, it, vi } from 'vitest';
import { refreshApp } from './refreshApp';

function withServiceWorker(sw: unknown) {
  Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: sw });
}

afterEach(() => {
  vi.useRealTimers();
  Reflect.deleteProperty(navigator, 'serviceWorker');
});

describe('refreshApp', () => {
  it('reloads the page when the browser has no service worker', async () => {
    const reload = vi.fn();
    await refreshApp(reload);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('checks for a new version before it reloads', async () => {
    const order: string[] = [];
    const update = vi.fn(async () => {
      order.push('update');
    });
    withServiceWorker({ getRegistration: async () => ({ update, installing: null, waiting: null }), addEventListener: vi.fn() });
    await refreshApp(() => order.push('reload'));
    expect(order).toEqual(['update', 'reload']);
  });

  it('waits for a new version to take over before it reloads', async () => {
    vi.useFakeTimers();
    const reload = vi.fn();
    let takeOver: (() => void) | null = null;
    withServiceWorker({
      getRegistration: async () => ({ update: async () => undefined, installing: {}, waiting: null }),
      addEventListener: (_name: string, cb: () => void) => {
        takeOver = cb;
      },
    });
    const done = refreshApp(reload);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(reload).not.toHaveBeenCalled();
    expect(takeOver).not.toBeNull();
    takeOver!();
    await done;
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('reloads anyway when the new version never takes over', async () => {
    vi.useFakeTimers();
    const reload = vi.fn();
    withServiceWorker({
      getRegistration: async () => ({ update: async () => undefined, installing: {}, waiting: null }),
      addEventListener: vi.fn(),
    });
    const done = refreshApp(reload);
    await vi.advanceTimersByTimeAsync(9_000);
    await done;
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('reloads when the version check fails or hangs', async () => {
    vi.useFakeTimers();
    const failed = vi.fn();
    withServiceWorker({ getRegistration: async () => ({ update: () => Promise.reject(new Error('offline')) }), addEventListener: vi.fn() });
    await refreshApp(failed);
    expect(failed).toHaveBeenCalledTimes(1);

    const hung = vi.fn();
    withServiceWorker({ getRegistration: () => new Promise(() => undefined), addEventListener: vi.fn() });
    const done = refreshApp(hung);
    await vi.advanceTimersByTimeAsync(5_000);
    await done;
    expect(hung).toHaveBeenCalledTimes(1);
  });
});
