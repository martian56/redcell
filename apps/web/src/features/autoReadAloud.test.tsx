import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import type { ChatMessage, HelperStatus } from '@redcell/api-client';
import { useReadAloud } from '@/store/readAloud';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => {
  const subs: ((m: ChatMessage) => void)[] = [];
  const unsub = vi.fn();
  const api = {
    chat: {
      subscribe: vi.fn((_runId: string, cb: (m: ChatMessage) => void) => {
        subs.push(cb);
        return unsub;
      }),
      speech: vi.fn(async () => new Blob(['x'])),
    },
  };
  return { subs, unsub, api, speakAvailable: true, helpersPending: false, helperEnabled: [] as (boolean | undefined)[] };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/features/hooks', () => ({
  useRuns: () => ({ data: [] }),
  useRun: () => ({ data: undefined }),
  useHelpers: (_runId: string | null, opts?: { enabled?: boolean }) => {
    h.helperEnabled.push(opts?.enabled);
    if (opts?.enabled === false || h.helpersPending) return { data: undefined };
    return { data: [{ task: 'speak', available: h.speakAvailable, reason: '' } as unknown as HelperStatus] };
  },
}));

import { readsAloud, useAutoReadAloud } from './autoReadAloud';

const realState = useReadAloud.getState();
const enqueue = vi.fn();
const stop = vi.fn();
const prime = vi.fn();

const msg = (id: string, role: ChatMessage['role'], text = 'Found an open port.', extra: Partial<ChatMessage> = {}) =>
  ({ id, runId: 'run-1', role, text, ts: '2026-12-21T10:00:00Z', ...extra }) as ChatMessage;

const emit = (m: ChatMessage) => act(() => h.subs.forEach((cb) => cb(m)));

beforeEach(() => {
  h.subs.length = 0;
  h.speakAvailable = true;
  h.helpersPending = false;
  h.unsub.mockClear();
  h.helperEnabled.length = 0;
  h.api.chat.subscribe.mockClear();
  h.api.chat.speech.mockClear();
  enqueue.mockClear();
  stop.mockClear();
  prime.mockClear();
  useReadAloud.setState({ enqueue, stop, prime, autoRead: true });
  useUI.setState({ activeSessionId: 'ses-1', activeRunId: 'run-1' });
});

afterEach(() => {
  useReadAloud.setState({ ...realState, autoRead: false });
});

describe('readsAloud', () => {
  it('reads assistant text only', () => {
    expect(readsAloud(msg('a', 'assistant'))).toBe(true);
    expect(readsAloud(msg('b', 'operator'))).toBe(false);
    expect(readsAloud(msg('c', 'assistant', '   '))).toBe(false);
    expect(readsAloud(msg('d', 'assistant', 'x', { card: { type: 'retry' } } as Partial<ChatMessage>))).toBe(false);
  });
});

describe('useAutoReadAloud', () => {
  it('does nothing while the setting is off', () => {
    useReadAloud.setState({ autoRead: false });
    renderHook(() => useAutoReadAloud());
    expect(h.api.chat.subscribe).not.toHaveBeenCalled();
    expect(h.helperEnabled.every((e) => e === false)).toBe(true);
  });

  it('reads nothing without a read aloud model', () => {
    h.speakAvailable = false;
    renderHook(() => useAutoReadAloud());
    emit(msg('m1', 'assistant'));
    expect(enqueue).not.toHaveBeenCalled();
  });

  it('holds replies that arrive while it is still checking for a model, then reads them', () => {
    h.helpersPending = true;
    const { rerender } = renderHook(() => useAutoReadAloud());
    expect(h.api.chat.subscribe).toHaveBeenCalledTimes(1);
    emit(msg('m1', 'assistant'));
    expect(enqueue).not.toHaveBeenCalled();
    h.helpersPending = false;
    rerender();
    expect(enqueue).toHaveBeenCalledTimes(1);
    expect(enqueue.mock.calls[0]![0]).toMatchObject({ id: 'm1', auto: true });
  });

  it('drops held replies when it turns out there is no model', () => {
    h.helpersPending = true;
    const { rerender } = renderHook(() => useAutoReadAloud());
    emit(msg('m1', 'assistant'));
    h.helpersPending = false;
    h.speakAvailable = false;
    rerender();
    expect(enqueue).not.toHaveBeenCalled();
  });

  it('forgets held replies when reading is stopped, but keeps later ones', () => {
    h.helpersPending = true;
    const { rerender } = renderHook(() => useAutoReadAloud());
    emit(msg('m1', 'assistant'));
    act(() => useReadAloud.setState((st) => ({ cancelled: st.cancelled + 1 })));
    emit(msg('m2', 'assistant'));
    h.helpersPending = false;
    rerender();
    expect(enqueue).toHaveBeenCalledTimes(1);
    expect(enqueue.mock.calls[0]![0]).toMatchObject({ id: 'm2' });
  });

  it('forgets held replies when the operator sends a message', () => {
    h.helpersPending = true;
    const { rerender } = renderHook(() => useAutoReadAloud());
    emit(msg('m1', 'assistant'));
    emit(msg('o1', 'operator'));
    h.helpersPending = false;
    rerender();
    expect(enqueue).not.toHaveBeenCalled();
  });

  it('listens to live messages only and queues each new reply once', () => {
    renderHook(() => useAutoReadAloud());
    expect(h.api.chat.subscribe).toHaveBeenCalledWith('run-1', expect.any(Function));
    expect(enqueue).not.toHaveBeenCalled();
    emit(msg('m1', 'assistant'));
    emit(msg('m1', 'assistant'));
    emit(msg('m2', 'assistant', ''));
    expect(enqueue).toHaveBeenCalledTimes(1);
    expect(enqueue.mock.calls[0]![0]).toMatchObject({ id: 'm1', auto: true });
  });

  it('cancels reading when the operator sends a message', () => {
    renderHook(() => useAutoReadAloud());
    emit(msg('o1', 'operator'));
    expect(stop).toHaveBeenCalledTimes(1);
    expect(enqueue).not.toHaveBeenCalled();
  });

  it('stops listening when the setting is turned off', () => {
    renderHook(() => useAutoReadAloud());
    expect(h.unsub).not.toHaveBeenCalled();
    act(() => useReadAloud.setState({ autoRead: false }));
    expect(h.unsub).toHaveBeenCalledTimes(1);
  });

  it('primes audio on the first tap so later replies can play', () => {
    renderHook(() => useAutoReadAloud());
    act(() => {
      window.dispatchEvent(new Event('pointerdown'));
      window.dispatchEvent(new Event('pointerdown'));
    });
    expect(prime).toHaveBeenCalledTimes(1);
  });
});
