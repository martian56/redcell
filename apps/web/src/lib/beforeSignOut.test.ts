import { afterEach, expect, it, vi } from 'vitest';
import { onBeforeSignOut, runBeforeSignOut } from './beforeSignOut';

afterEach(() => {
  vi.useRealTimers();
});

it('runs the registered tasks and forgets the removed ones', async () => {
  const kept = vi.fn(async () => undefined);
  const removed = vi.fn(async () => undefined);
  const forgetKept = onBeforeSignOut(kept);
  onBeforeSignOut(removed)();
  await runBeforeSignOut();
  forgetKept();
  expect(kept).toHaveBeenCalledTimes(1);
  expect(removed).not.toHaveBeenCalled();
});

it('goes on when a task fails', async () => {
  const forget = onBeforeSignOut(() => Promise.reject(new Error('503')));
  await expect(runBeforeSignOut()).resolves.toBeUndefined();
  forget();
});

it('stops waiting for a task that never ends', async () => {
  vi.useFakeTimers();
  const forget = onBeforeSignOut(() => new Promise(() => undefined));
  const done = vi.fn();
  void runBeforeSignOut().then(done);
  await vi.advanceTimersByTimeAsync(2999);
  expect(done).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1);
  expect(done).toHaveBeenCalledTimes(1);
  forget();
});
