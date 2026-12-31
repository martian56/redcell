import { expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { EventMsg, ListQuery } from '@redcell/api-client';

const h = vi.hoisted(() => ({ api: null as unknown }));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useRunEventLog } from './hooks';

const event = (id: string, minute: number): EventMsg => ({
  id, runId: 'run-1', source: 'recon', type: 'tool', text: id, ts: `2026-12-01T09:0${minute}:00Z`,
});

const series = (count: number, runId = 'run-1'): EventMsg[] =>
  Array.from({ length: count }, (_, i) => {
    const n = count - i;
    return {
      id: `ev-${n}`,
      runId,
      source: 'recon',
      type: 'tool',
      text: `event ${n}`,
      ts: new Date(Date.UTC(2026, 11, 1, 9, 0, n)).toISOString(),
    };
  });

function setup(store: EventMsg[]) {
  let emit: (e: EventMsg) => void = () => undefined;
  let link: (up: boolean) => void = () => undefined;
  const history = vi.fn(async (_run: string, params?: ListQuery) => {
    const offset = params?.offset ?? 0;
    const limit = params?.limit ?? store.length;
    return store.slice(offset, offset + limit);
  });
  h.api = {
    events: {
      history,
      subscribe: (_run: string, cb: (e: EventMsg) => void, onLink?: (up: boolean) => void) => {
        emit = cb;
        if (onLink) link = onLink;
        return () => undefined;
      },
    },
  };
  return {
    history,
    emit: (e: EventMsg) => emit(e),
    drop: () => link(false),
    restore: () => link(true),
    reconnect: () => {
      link(false);
      link(true);
    },
  };
}

it('drops the oldest events, not newer history, when a retry fills the log', async () => {
  let emit: (e: EventMsg) => void = () => undefined;
  const history = vi.fn<() => Promise<EventMsg[]>>().mockRejectedValueOnce(new Error('503'));
  h.api = {
    events: {
      history,
      subscribe: (_run: string, cb: (e: EventMsg) => void) => {
        emit = cb;
        return () => undefined;
      },
    },
  };
  const { result } = renderHook(() => useRunEventLog('run-1', 3));
  await waitFor(() => expect(result.current.failed).toBe(true));
  act(() => emit(event('old', 1)));
  act(() => emit(event('live', 3)));
  expect(result.current.events.map((e) => e.id)).toEqual(['live', 'old']);

  history.mockResolvedValueOnce([event('newest', 4), event('live', 3), event('middle', 2)]);
  await act(async () => void result.current.retry());
  await waitFor(() => expect(result.current.failed).toBe(false));
  expect(result.current.events.map((e) => e.id)).toEqual(['newest', 'live', 'middle']);
});

it('loads earlier events with offset and keeps loaded rows across reconnect and live updates', async () => {
  const store = series(100);
  const { history, emit, reconnect } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 80));
  await waitFor(() => expect(result.current.events).toHaveLength(80));
  expect(result.current.hasMore).toBe(true);

  await act(() => result.current.loadMore());
  expect(history).toHaveBeenLastCalledWith('run-1', { limit: 80, offset: 80 });
  expect(result.current.events).toHaveLength(100);
  expect(result.current.events[0]?.id).toBe('ev-100');
  expect(result.current.events[99]?.id).toBe('ev-1');
  expect(result.current.hasMore).toBe(false);

  const missed: EventMsg = {
    id: 'ev-101',
    runId: 'run-1',
    source: 'recon',
    type: 'tool',
    text: 'event 101',
    ts: new Date(Date.UTC(2026, 11, 1, 9, 0, 101)).toISOString(),
  };
  const live: EventMsg = {
    id: 'ev-102',
    runId: 'run-1',
    source: 'recon',
    type: 'tool',
    text: 'event 102',
    ts: new Date(Date.UTC(2026, 11, 1, 9, 0, 102)).toISOString(),
  };
  store.unshift(missed);
  act(() => reconnect());
  await waitFor(() => expect(result.current.events[0]?.id).toBe('ev-101'));
  expect(result.current.events).toHaveLength(101);
  expect(result.current.hasMore).toBe(false);

  act(() => emit(live));
  expect(result.current.events).toHaveLength(102);
  expect(result.current.events[0]?.id).toBe('ev-102');
  expect(result.current.events[101]?.id).toBe('ev-1');
});

it('does not evict the boundary event when a live event arrives while loading earlier events', async () => {
  const store = series(100);
  const { history, emit } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 80));
  await waitFor(() => expect(result.current.events).toHaveLength(80));

  let resolveOlder: (rows: EventMsg[]) => void = () => undefined;
  history.mockImplementationOnce(() => new Promise((r) => { resolveOlder = r; }));

  let pending: Promise<void> = Promise.resolve();
  act(() => { pending = result.current.loadMore(); });
  expect(result.current.loadingMore).toBe(true);

  const live: EventMsg = {
    id: 'ev-101',
    runId: 'run-1',
    source: 'recon',
    type: 'tool',
    text: 'event 101',
    ts: new Date(Date.UTC(2026, 11, 1, 9, 0, 101)).toISOString(),
  };
  act(() => emit(live));
  expect(result.current.events).toHaveLength(81);
  expect(result.current.events[80]?.id).toBe('ev-21');

  await act(async () => {
    resolveOlder(store.slice(80, 100));
    await pending;
  });
  expect(result.current.loadingMore).toBe(false);
  expect(result.current.hasMore).toBe(false);
  expect(result.current.events).toHaveLength(101);
  expect(result.current.events[0]?.id).toBe('ev-101');
  expect(result.current.events[80]?.id).toBe('ev-21');
  expect(result.current.events[81]?.id).toBe('ev-20');
  expect(result.current.events[100]?.id).toBe('ev-1');
});

it('keeps existing rows and hasMore when loading earlier events fails, then retries', async () => {
  const store = series(90);
  const { history } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 80));
  await waitFor(() => expect(result.current.events).toHaveLength(80));

  history.mockRejectedValueOnce(new Error('503'));
  await act(() => result.current.loadMore());
  expect(result.current.events).toHaveLength(80);
  expect(result.current.hasMore).toBe(true);
  expect(result.current.loadingMore).toBe(false);
  expect(result.current.loadMoreFailed).toBe(true);

  await act(() => result.current.loadMore());
  expect(result.current.events).toHaveLength(90);
  expect(result.current.hasMore).toBe(false);
  expect(result.current.loadMoreFailed).toBe(false);
});

it('sets hasMore when live events push older rows past the initial cap', async () => {
  const store = series(4);
  const { emit } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(4));
  expect(result.current.hasMore).toBe(false);

  act(() => emit(event('ev-5', 5)));
  expect(result.current.events).toHaveLength(5);
  expect(result.current.hasMore).toBe(false);

  act(() => emit(event('ev-6', 6)));
  expect(result.current.events).toHaveLength(5);
  expect(result.current.hasMore).toBe(true);
});

it('ignores a stale loadMore response after switching runs', async () => {
  let resolveOld: (rows: EventMsg[]) => void = () => undefined;
  const run1 = series(4, 'run-1');
  const run2 = series(1, 'run-2');
  const history = vi.fn((run: string, params?: ListQuery) => {
    if (run === 'run-1' && (params?.offset ?? 0) > 0) {
      return new Promise<EventMsg[]>((r) => { resolveOld = r; });
    }
    return Promise.resolve(run === 'run-1' ? run1.slice(0, 3) : run2);
  });
  h.api = {
    events: {
      history,
      subscribe: () => () => undefined,
    },
  };
  const { result, rerender } = renderHook(({ id }) => useRunEventLog(id, 3), {
    initialProps: { id: 'run-1' },
  });
  await waitFor(() => expect(result.current.events).toHaveLength(3));
  let pending: Promise<void> = Promise.resolve();
  act(() => { pending = result.current.loadMore(); });
  rerender({ id: 'run-2' });
  await waitFor(() => expect(result.current.events.map((e) => e.runId)).toEqual(['run-2']));
  await act(async () => {
    resolveOld([run1[3]!]);
    await pending;
  });
  expect(result.current.events.map((e) => e.runId)).toEqual(['run-2']);
  expect(result.current.hasMore).toBe(false);
  expect(result.current.loadingMore).toBe(false);
});

it('starts over from the newest page when more than a page was missed while disconnected', async () => {
  const store = series(10);
  const { history, reconnect } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(5));
  await act(() => result.current.loadMore());
  expect(result.current.events).toHaveLength(10);

  store.unshift(...series(17).slice(0, 7));
  act(() => reconnect());
  await waitFor(() => expect(result.current.events[0]?.id).toBe('ev-17'));
  expect(result.current.events.map((e) => e.id)).toEqual(['ev-17', 'ev-16', 'ev-15', 'ev-14', 'ev-13']);
  expect(result.current.hasMore).toBe(true);

  await act(() => result.current.loadMore());
  expect(history).toHaveBeenLastCalledWith('run-1', { limit: 5, offset: 5 });
  expect(result.current.events.map((e) => e.id)).toEqual(store.slice(0, 10).map((e) => e.id));
});

it.each([
  ['the reconnect answers first', true, false],
  ['the earlier page answers first', false, false],
  ['the reconnect answers first in an expanded list', true, true],
  ['the earlier page answers first in an expanded list', false, true],
])('reaches every event when a long disconnect overlaps Show earlier and %s', async (_case, reconnectFirst, expanded) => {
  const store = series(12);
  const { history, reconnect } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(5));
  if (expanded) await act(() => result.current.loadMore());

  store.unshift(...series(30).slice(0, 18));
  const answers: Array<() => void> = [];
  history.mockImplementation(
    (_run, params) =>
      new Promise((resolve) => {
        const offset = params?.offset ?? 0;
        const rows = store.slice(offset, offset + (params?.limit ?? store.length));
        answers.push(() => resolve(rows));
      }),
  );
  let pending: Promise<void> = Promise.resolve();
  act(() => { pending = result.current.loadMore(); });
  act(() => reconnect());
  await waitFor(() => expect(answers).toHaveLength(2));
  const [earlier, latest] = answers;
  await act(async () => (reconnectFirst ? latest : earlier)!());
  await act(async () => (reconnectFirst ? earlier : latest)!());
  await act(() => pending);
  expect(result.current.events.map((e) => e.id)).toEqual(store.slice(0, 5).map((e) => e.id));
  expect(result.current.loadingMore).toBe(false);

  history.mockImplementation(async (_run, params) => {
    const offset = params?.offset ?? 0;
    return store.slice(offset, offset + (params?.limit ?? store.length));
  });
  while (result.current.hasMore) await act(() => result.current.loadMore());
  expect(result.current.events.map((e) => e.id)).toEqual(store.map((e) => e.id));
});

it('starts over when live events after a long disconnect hide the gap', async () => {
  const store = series(10);
  const { emit, drop, restore, history } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(5));
  await act(() => result.current.loadMore());
  await act(() => result.current.loadMore());
  expect(result.current.events).toHaveLength(10);
  expect(result.current.hasMore).toBe(false);

  act(() => drop());
  store.unshift(...series(35).slice(0, 25));
  let answer: () => void = () => undefined;
  history.mockImplementationOnce(() => new Promise((resolve) => { answer = () => resolve(store.slice(0, 5)); }));
  act(() => restore());
  act(() => store.slice(0, 5).reverse().forEach(emit));
  await act(async () => answer());
  expect(result.current.events.map((e) => e.id)).toEqual(['ev-35', 'ev-34', 'ev-33', 'ev-32', 'ev-31']);
  expect(result.current.hasMore).toBe(true);

  while (result.current.hasMore) await act(() => result.current.loadMore());
  expect(result.current.events.map((e) => e.id)).toEqual(store.map((e) => e.id));
});

it('ignores a reconnect answer that comes after a newer one', async () => {
  const store = series(10);
  const { history, reconnect } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(5));
  await act(() => result.current.loadMore());

  store.unshift(series(11)[0]!);
  const old = store.slice(0, 5);
  let answerOld: () => void = () => undefined;
  history.mockImplementationOnce(() => new Promise((resolve) => { answerOld = () => resolve(old); }));
  act(() => reconnect());

  store.unshift(...series(30).slice(0, 19));
  act(() => reconnect());
  await waitFor(() => expect(result.current.events[0]?.id).toBe('ev-30'));
  await act(() => result.current.loadMore());
  await act(async () => answerOld());

  while (result.current.hasMore) await act(() => result.current.loadMore());
  expect(result.current.events.map((e) => e.id)).toEqual(store.map((e) => e.id));
});

const lateEvent = (second: number): EventMsg => ({
  id: 'late', runId: 'run-1', source: 'recon', type: 'tool', text: 'late',
  ts: new Date(Date.UTC(2026, 11, 1, 9, 0, second, 500)).toISOString(),
});

function insertByTime(store: EventMsg[], e: EventMsg) {
  store.push(e);
  store.sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts));
}

it.each([
  ['below the first page', 0, 5],
  ['below an expanded list', 1, 5],
  ['inside the first page', 0, 17],
  ['inside an expanded list', 1, 12],
])('reaches every event when one arrives late %s', async (_case, pages, second) => {
  const store = series(20);
  const { emit } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(5));
  for (let i = 0; i < pages; i += 1) await act(() => result.current.loadMore());

  const late = lateEvent(second);
  insertByTime(store, late);
  act(() => emit(late));
  while (result.current.hasMore) await act(() => result.current.loadMore());
  expect(result.current.events.map((e) => e.id)).toEqual(store.map((e) => e.id));
});

it.each([
  ['inside the page that is loading', 12],
  ['below the page that is loading', 5],
])('reaches every event when one arrives late %s', async (_case, second) => {
  const store = series(20);
  const { emit, history } = setup(store);
  const { result } = renderHook(() => useRunEventLog('run-1', 5));
  await waitFor(() => expect(result.current.events).toHaveLength(5));

  let answer: () => void = () => undefined;
  const page = store.slice(5, 10);
  history.mockImplementationOnce(() => new Promise((resolve) => { answer = () => resolve(page); }));
  let pending: Promise<void> = Promise.resolve();
  act(() => { pending = result.current.loadMore(); });
  const late = lateEvent(second);
  insertByTime(store, late);
  act(() => emit(late));
  await act(async () => {
    answer();
    await pending;
  });
  while (result.current.hasMore) await act(() => result.current.loadMore());
  expect(result.current.events.map((e) => e.id)).toEqual(store.map((e) => e.id));
});
