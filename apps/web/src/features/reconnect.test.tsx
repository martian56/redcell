import { beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, renderHook, screen } from '@testing-library/react';
import type { ChatMessage, EventMsg, LinkListener } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const chatLinks: LinkListener[] = [];
  const eventLinks: LinkListener[] = [];
  const store = { chat: [] as ChatMessage[], events: [] as EventMsg[] };
  const api = {
    chat: {
      sessionHistory: async () => [...store.chat],
      history: async () => [...store.chat],
      subscribe: (_run: string, _cb: unknown, onLink: LinkListener) => {
        chatLinks.push(onLink);
        return () => undefined;
      },
    },
    events: {
      history: async () => [...store.events],
      subscribe: (_run: string, _cb: unknown, onLink: LinkListener) => {
        eventLinks.push(onLink);
        return () => undefined;
      },
    },
    runs: {
      get: async () => ({ id: 'run-1', status: 'completed' }),
      plan: async (): Promise<unknown> => 'old',
      context: async () => ({ agent: null, pending: false }),
      compactions: async (): Promise<unknown> => 'old',
    },
  };
  return { api, store, chatLinks, eventLinks };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { LiveFeedPanel } from '@/app/panels/LiveFeedPanel';
import { Reconnecting } from '@/components/ui/Reconnecting';
import { useUI } from '@/store/ui';
import { useCompactions, useRunContext } from './contextHooks';
import { usePlan, useRunEventLog, useSessionChat } from './hooks';

const message = (id: string, ts: string) =>
  ({ id, runId: 'run-1', role: 'assistant', text: id, ts }) as unknown as ChatMessage;
const event = (id: string, ts: string) =>
  ({ id, runId: 'run-1', source: 'orchestrator', type: 'tool', text: id, ts }) as unknown as EventMsg;

const LOST = 'Connection lost. Reconnecting...';
const settle = () => act(async () => new Promise((r) => setTimeout(r, 0)));

beforeEach(() => {
  h.chatLinks.length = 0;
  h.eventLinks.length = 0;
  h.store.chat = [message('first', '2026-12-01T09:00:00Z')];
  h.store.events = [event('scan started', '2026-12-01T09:00:00Z')];
  useUI.setState({ activeRunId: 'run-1' });
});

function Chat({ run = 'run-1' }: { run?: string }) {
  const { messages } = useSessionChat('ses-1', run);
  return (
    <div>
      <Reconnecting link="chat:run-1" />
      {messages.map((m) => (
        <p key={m.id}>{m.text}</p>
      ))}
    </div>
  );
}

it('shows that the chat is offline and loads what was missed when it is back', async () => {
  const view = render(<Chat />);
  await settle();
  expect(screen.queryByRole('status')).toBeNull();

  act(() => h.chatLinks[0]!(false));
  expect(screen.getByRole('status')).toHaveTextContent(LOST);

  h.store.chat = [...h.store.chat, message('missed', '2026-12-01T09:01:00Z')];
  act(() => h.chatLinks[0]!(true));
  await settle();
  expect(screen.queryByRole('status')).toBeNull();
  expect(screen.getByText('missed')).toBeInTheDocument();
  expect(screen.getAllByText('first')).toHaveLength(1);

  act(() => h.chatLinks[0]!(false));
  view.unmount();
  render(<Reconnecting link="chat:run-1" />);
  expect(screen.queryByRole('status')).toBeNull();
});

it('tries again when what was missed could not be loaded', async () => {
  render(<Chat />);
  await settle();
  vi.useFakeTimers();
  const load = vi.spyOn(h.api.chat, 'sessionHistory').mockRejectedValueOnce(new Error('503'));
  act(() => h.chatLinks[0]!(false));
  h.store.chat = [...h.store.chat, message('missed', '2026-12-01T09:01:00Z')];
  act(() => h.chatLinks[0]!(true));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.queryByText('missed')).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(1000));
  vi.useRealTimers();
  expect(screen.getByText('missed')).toBeInTheDocument();
  load.mockRestore();
});

it('loads what an earlier run missed when a new run starts while the chat is offline', async () => {
  const history = vi.spyOn(h.api.chat, 'history').mockResolvedValue([]);
  const view = render(<Chat />);
  await settle();
  act(() => h.chatLinks[0]!(false));
  h.store.chat = [...h.store.chat, message('missed', '2026-12-01T09:01:00Z')];
  view.rerender(<Chat run="run-2" />);
  await settle();
  expect(screen.getByText('missed')).toBeInTheDocument();
  history.mockRestore();
});

function renderFeed() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LiveFeedPanel />
    </QueryClientProvider>,
  );
}

it('puts missed activity in its place, newest first', async () => {
  renderFeed();
  await settle();
  act(() => h.eventLinks[0]!(false));
  expect(screen.getByRole('status')).toHaveTextContent(LOST);

  h.store.events = [
    event('port 80 open', '2026-12-01T09:02:00Z'),
    event('port 22 open', '2026-12-01T09:01:00Z'),
    ...h.store.events,
  ];
  act(() => h.eventLinks[0]!(true));
  await settle();
  expect(screen.queryByRole('status')).toBeNull();
  expect(screen.getAllByText(/scan started|open$/).map((e) => e.textContent!.replace('TOOL', ''))).toEqual([
    'port 80 open',
    'port 22 open',
    'scan started',
  ]);
});

it('clears a failed load once a reconnect brings the activity in', async () => {
  const load = vi.spyOn(h.api.events, 'history').mockRejectedValueOnce(new Error('503'));
  renderFeed();
  await settle();
  expect(screen.getByRole('alert')).toHaveTextContent('Could not load the activity.');
  act(() => h.eventLinks[0]!(false));
  act(() => h.eventLinks[0]!(true));
  await settle();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getByText('scan started')).toBeInTheDocument();
  load.mockRestore();
});

it('clears a failed chat load once a reconnect brings the messages in', async () => {
  const load = vi.spyOn(h.api.chat, 'sessionHistory').mockRejectedValueOnce(new Error('503'));
  const { result } = renderHook(() => useSessionChat('ses-1', 'run-1'));
  await settle();
  expect(result.current.failed).toBe(true);
  act(() => h.chatLinks[0]!(false));
  act(() => h.chatLinks[0]!(true));
  await settle();
  expect(result.current.failed).toBe(false);
  expect(result.current.loaded).toBe(true);
  load.mockRestore();
});

it('ignores a first activity load that fails after a reconnect already recovered', async () => {
  let fail: (err: Error) => void = () => undefined;
  const load = vi
    .spyOn(h.api.events, 'history')
    .mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
  const { result } = renderHook(() => useRunEventLog('run-1'));
  act(() => h.eventLinks[0]!(false));
  act(() => h.eventLinks[0]!(true));
  await settle();
  expect(result.current.events).toHaveLength(1);
  fail(new Error('504'));
  await settle();
  expect(result.current.failed).toBe(false);
  load.mockRestore();
});

it('ignores a first chat load that fails after a reconnect already recovered', async () => {
  let fail: (err: Error) => void = () => undefined;
  const load = vi
    .spyOn(h.api.chat, 'sessionHistory')
    .mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
  const { result } = renderHook(() => useSessionChat('ses-1', 'run-1'));
  act(() => h.chatLinks[0]!(false));
  act(() => h.chatLinks[0]!(true));
  await settle();
  expect(result.current.loaded).toBe(true);
  fail(new Error('504'));
  await settle();
  expect(result.current.failed).toBe(false);
  load.mockRestore();
});

it.each([
  ['plan', () => usePlan('run-1')],
  [
    'compactions',
    () => {
      useRunContext('run-1');
      return useCompactions('run-1');
    },
  ],
] as const)('keeps trying to load the %s after a reconnect until it works', async (name, useData) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  vi.useFakeTimers();
  const { result, unmount } = renderHook(() => useData(), { wrapper });
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(result.current.data).toBe('old');

  const load = vi.spyOn(h.api.runs, name).mockRejectedValue(new Error('503'));
  act(() => h.eventLinks.forEach((report) => report(false)));
  act(() => h.eventLinks.forEach((report) => report(true)));
  await act(() => vi.advanceTimersByTimeAsync(3500));
  expect(load.mock.calls.length).toBeGreaterThan(2);
  expect(result.current.data).toBe('old');

  load.mockResolvedValue('new');
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(result.current.data).toBe('new');
  unmount();
  vi.useRealTimers();
  load.mockRestore();
});
