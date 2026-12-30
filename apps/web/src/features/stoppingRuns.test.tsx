import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Run } from '@redcell/api-client';

const h = vi.hoisted(() => ({ api: { runs: { stop: vi.fn(), get: vi.fn() } } }));
vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useRun, useRunControls } from './hooks';
import { STOP_CHANNEL, followStops, useStoppingRuns, type StopMessage, type StopQuestion } from './stoppingRuns';

class FakeChannel {
  static all: FakeChannel[] = [];
  static sent: (StopMessage | StopQuestion)[] = [];
  onmessage: ((e: MessageEvent) => void) | null = null;
  constructor(public name: string) {
    FakeChannel.all.push(this);
  }
  postMessage(data: StopMessage | StopQuestion) {
    FakeChannel.sent.push(data);
    for (const c of FakeChannel.all) if (c !== this && c.name === this.name) c.onmessage?.({ data } as MessageEvent);
  }
  close() {
    FakeChannel.all = FakeChannel.all.filter((c) => c !== this);
  }
}

const running = { id: 'r', sessionId: 's', status: 'running' } as Run;
const stopped = { ...running, status: 'stopped' } as Run;

let qc: QueryClient;
let unfollow: () => void;
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
const fromChat = (message: Omit<StopMessage, 'from' | 'attempt'>, attempt = 'first') =>
  act(async () => new FakeChannel(STOP_CHANNEL).postMessage({ from: 'chat-window', attempt, ...message }));
const announced = () => FakeChannel.sent.filter((m): m is StopMessage => 'pending' in m);

beforeEach(() => {
  FakeChannel.all = [];
  FakeChannel.sent = [];
  vi.stubGlobal('BroadcastChannel', FakeChannel);
  h.api.runs.stop.mockReset();
  h.api.runs.get.mockReset().mockResolvedValue(running);
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  unfollow = followStops(qc);
});

afterEach(() => {
  act(() => unfollow());
  qc.clear();
  vi.unstubAllGlobals();
});

describe('a stop sent from another window', () => {
  it('counts as stopping until the run reads back as stopped here', async () => {
    const { result } = renderHook(() => ({ run: useRun('r').data, stopping: useStoppingRuns() }), { wrapper });
    await waitFor(() => expect(result.current.run?.status).toBe('running'));
    await fromChat({ id: 'r', pending: true });
    expect(result.current.stopping).toEqual(['r']);

    let readBack: (r: Run) => void = () => undefined;
    h.api.runs.get.mockReturnValue(new Promise<Run>((yes) => (readBack = yes)));
    await fromChat({ id: 'r', pending: false, run: stopped });
    await waitFor(() => expect(result.current.run?.status).toBe('stopped'));
    expect(result.current.stopping).toEqual(['r']);
    await act(async () => readBack(stopped));
    await waitFor(() => expect(result.current.stopping).toEqual([]));
  });

  it('no longer counts once it failed', async () => {
    const { result } = renderHook(() => useStoppingRuns(), { wrapper });
    await fromChat({ id: 'r', pending: true });
    expect(result.current).toEqual(['r']);
    await fromChat({ id: 'r', pending: false });
    expect(result.current).toEqual([]);
  });

  it('still counts while a second attempt is on its way after the first failed', async () => {
    const { result } = renderHook(() => useStoppingRuns(), { wrapper });
    await fromChat({ id: 'r', pending: true });
    await fromChat({ id: 'r', pending: true }, 'second');
    await fromChat({ id: 'r', pending: false });
    expect(result.current).toEqual(['r']);
    await fromChat({ id: 'r', pending: false }, 'second');
    expect(result.current).toEqual([]);
  });

  it('is found by a console that opens after it was sent', async () => {
    act(() => unfollow());
    const chat = new FakeChannel(STOP_CHANNEL);
    chat.onmessage = (e) => {
      if ('asking' in e.data) chat.postMessage({ from: 'chat-window', attempt: 'first', id: 'r', pending: true });
    };
    const { result } = renderHook(() => useStoppingRuns(), { wrapper });
    expect(result.current).toEqual([]);
    act(() => {
      unfollow = followStops(qc);
    });
    expect(result.current).toEqual(['r']);
  });
});

describe('a stop sent from this window', () => {
  it('tells the other windows when it starts and when it is done', async () => {
    h.api.runs.stop.mockResolvedValue(stopped);
    const { result } = renderHook(() => useRunControls(), { wrapper });
    act(() => result.current.stop.mutate('r'));
    await waitFor(() => expect(result.current.stop.isSuccess).toBe(true));
    expect(announced()).toMatchObject([{ id: 'r', pending: true }, { id: 'r', pending: false, run: stopped }]);
  });

  it('answers a console that opens while it is on its way, and not after', async () => {
    let answer: (r: Run) => void = () => undefined;
    h.api.runs.stop.mockReturnValue(new Promise<Run>((yes) => (answer = yes)));
    const { result } = renderHook(() => useRunControls(), { wrapper });
    act(() => result.current.stop.mutate('r'));
    await waitFor(() => expect(announced()).toHaveLength(1));
    const console = new FakeChannel(STOP_CHANNEL);
    act(() => console.postMessage({ from: 'new-window', asking: true }));
    expect(announced().at(-1)).toMatchObject({ id: 'r', pending: true, attempt: announced()[0]!.attempt });
    expect(announced()).toHaveLength(2);
    await act(async () => answer(stopped));
    await waitFor(() => expect(announced()).toHaveLength(3));
    act(() => console.postMessage({ from: 'new-window', asking: true }));
    expect(announced()).toHaveLength(3);
  });

  it('tells them when it failed', async () => {
    h.api.runs.stop.mockRejectedValue(new Error('500'));
    const { result } = renderHook(() => useRunControls(), { wrapper });
    act(() => result.current.stop.mutate('r'));
    await waitFor(() => expect(result.current.stop.isError).toBe(true));
    expect(announced().map((m) => [m.pending, m.run])).toEqual([[true, undefined], [false, undefined]]);
  });

  it('tells them it is over when the window closes first', async () => {
    h.api.runs.stop.mockReturnValue(new Promise(() => undefined));
    const { result } = renderHook(() => useRunControls(), { wrapper });
    act(() => result.current.stop.mutate('r'));
    await waitFor(() => expect(announced()).toHaveLength(1));
    window.dispatchEvent(new Event('pagehide'));
    expect(announced().at(-1)).toMatchObject({ id: 'r', pending: false });
  });
});
