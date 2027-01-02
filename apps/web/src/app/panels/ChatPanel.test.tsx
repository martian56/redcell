import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { useToasts } from '@/components/ui/toast';
import { shortDate } from '@/lib/format';
import { useReadAloud } from '@/store/readAloud';
import type { ChatAttachment, ChatMessage, ChatSendOptions, EventMsg, Run, Session, Skill } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = {
    activeRunId: 'run-2' as string | null,
    activeSessionId: 'ses-1',
    runReveal: null as { runId: string; n: number } | null,
    questionFocus: null as { messageId: string; n: number } | null,
    questionHandled: vi.fn(),
    approvalFocus: null as { eventId: string; n: number } | null,
    approvalHandled: vi.fn(),
  };
  const runs: Run[] = [
    {
      id: 'run-2', sessionId: 'ses-1', name: 'Retest', status: 'running', phase: 'Exploitation',
      startedAt: '2026-12-02T10:00:00Z', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm',
    },
    {
      id: 'run-1', sessionId: 'ses-1', name: 'Full assessment', status: 'completed', phase: 'Report',
      startedAt: '2026-12-01T09:00:00Z', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm',
    },
  ];
  const thread: ChatMessage[] = [
    { id: 'm1', runId: 'run-1', role: 'operator', text: 'Start with the login page', ts: '2026-12-01T09:01:00Z' },
    {
      id: 'm2', runId: 'run-1', role: 'assistant', text: 'Which scope first?', options: ['Web only', 'Everything'],
      ts: '2026-12-01T09:02:00Z',
    },
    {
      id: 'm4', runId: 'run-2', role: 'operator', text: 'Check the search box', playbooks: ['SQL injection testing'],
      ts: '2026-12-02T10:00:30Z',
    },
    {
      id: 'm3', runId: 'run-2', role: 'assistant', text: 'Retest which finding?', options: ['F-1', 'F-2'],
      ts: '2026-12-02T10:01:00Z',
    },
  ];
  const skill = (name: string, kinds: Skill['kinds'], enabled = true): Skill => ({
    name, description: `${name} steps`, kinds, keywords: [], source: 'builtin', enabled,
    overridesBuiltin: false, customized: false,
  });
  const skills: Skill[] = [
    skill('SQL injection testing', ['network', 'general']),
    skill('Cross-site scripting testing', ['network', 'general']),
    skill('Secrets and credentials in source code', ['code']),
    skill('Turned off playbook', ['general'], false),
  ];
  const session = { id: 'ses-1', name: 'Acme', kind: 'general' } as Session;
  let sent = 0;
  const send = vi.fn(async (runId: string, text: string, opts?: ChatSendOptions): Promise<ChatMessage> => ({
    id: `sent-${++sent}`, runId, role: 'operator', text, ts: '2026-12-02T10:05:00Z',
    ...(opts?.playbooks ? { playbooks: opts.playbooks } : {}),
  }));
  const sessionHistory = vi.fn(async () => thread);
  const runHistory = vi.fn(async (runId: string) => thread.filter((m) => m.runId === runId));
  const api = {
    chat: {
      sessionHistory,
      history: runHistory,
      subscribe: vi.fn(() => () => undefined),
      send,
    },
    runs: {
      list: vi.fn(async () => runs),
      get: vi.fn(async (id: string) => runs.find((r) => r.id === id)),
      pause: vi.fn(async (id: string) => runs.find((r) => r.id === id)),
      resume: vi.fn(async (id: string) => runs.find((r) => r.id === id)),
      stop: vi.fn(async (id: string) => runs.find((r) => r.id === id)),
    },
    sessions: { get: vi.fn(async () => session) },
    settings: {
      get: vi.fn(async () => ({ llm: { provider: 'p', model: 'm' } })),
      availableModels: vi.fn(async () => [{ provider: 'p', providerLabel: 'P', model: 'm' }]),
    },
    skills: { list: vi.fn(async () => skills) },
    events: { subscribe: vi.fn(() => () => undefined), history: vi.fn(async () => []), sessionHistory: vi.fn(async (): Promise<EventMsg[]> => []) },
    interceptions: {
      listEvents: vi.fn(async () => []),
      decideEvent: vi.fn(async () => ({})),
    },
    findings: { list: vi.fn(async () => []) },
    loot: { list: vi.fn(async () => []) },
    files: {
      downloadUrl: (id: string) => `/files/${id}`,
      upload: vi.fn(),
      attach: vi.fn(async (_sessionId: string, file: File): Promise<ChatAttachment> => ({
        fileId: `f-${file.name}`, filename: file.name, contentType: file.type, size: file.size,
      })),
    },
  };
  return { ui, runs, thread, api, sessionHistory, send, skills };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
const markdownRenders = vi.hoisted(() => ({ count: 0 }));
vi.mock('@/components/ui/MarkdownBody', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/components/ui/MarkdownBody')>();
  return {
    ...actual,
    default: (props: Parameters<typeof actual.default>[0]) => {
      markdownRenders.count += 1;
      return actual.default(props);
    },
  };
});
const voiceHook = vi.hoisted(() => ({
  onSend: null as null | ((text: string, att: ChatAttachment) => Promise<void> | void),
  shown: {} as { state?: 'working' | 'failed'; error?: string },
}));
vi.mock('./chat/voice', async (importOriginal) => {
  const real = await importOriginal<typeof import('./chat/voice')>();
  return {
    ...real,
    useVoiceMessage: (opts: Parameters<typeof real.useVoiceMessage>[0]) => {
      voiceHook.onSend = opts.onSend;
      return { ...real.useVoiceMessage(opts), ...voiceHook.shown };
    },
  };
});
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import {
  ChatPanel,
  emptyRunLine,
  isImageType,
  liveStatus,
  newestRunId,
  runDividerLabel,
  startsRun,
  threadRows,
  withKnowledge,
} from './ChatPanel';

beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
});

beforeEach(() => {
  useToasts.setState({ toasts: [] });
  h.send.mockClear();
  h.api.runs.pause.mockClear();
  h.api.runs.stop.mockClear();
});

let qc: QueryClient;

function panel() {
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ChatPanel />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

function renderPanel() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(panel());
}

function ev(type: EventMsg['type'], text: string, ts: string): EventMsg {
  return { id: `e-${ts}`, ts, runId: 'run-1', source: 'orchestrator', type, text };
}

describe('liveStatus', () => {
  const since = Date.parse('2026-01-01T00:00:10Z');

  it('surfaces the most recent activity after the operator message', () => {
    const events = [
      ev('tool', 'nmap -sV 10.0.0.1', '2026-01-01T00:00:12Z'),
      ev('thought', 'the login form looks injectable', '2026-01-01T00:00:11Z'),
    ];
    expect(liveStatus(events, since)).toEqual({ label: 'Running', detail: 'nmap -sV 10.0.0.1' });
  });

  it('ignores events older than the operator message', () => {
    const events = [ev('tool', 'stale command', '2026-01-01T00:00:05Z')];
    expect(liveStatus(events, since)).toEqual({ label: 'Thinking' });
  });

  it('skips event types it does not surface and collapses whitespace', () => {
    const events = [
      ev('steer', 'operator steered', '2026-01-01T00:00:13Z'),
      ev('thought', 'first  I  will\nmap the host', '2026-01-01T00:00:12Z'),
    ];
    expect(liveStatus(events, since)).toEqual({ label: 'Thinking', detail: 'first I will map the host' });
  });

  it('falls back to a generic label when there is no fresh activity', () => {
    expect(liveStatus([], since)).toEqual({ label: 'Thinking' });
  });
});

describe('isImageType', () => {
  it('is true for image content types', () => {
    expect(isImageType('image/png')).toBe(true);
    expect(isImageType('image/jpeg')).toBe(true);
  });

  it('is false for non-image content types', () => {
    expect(isImageType('application/pdf')).toBe(false);
    expect(isImageType('text/plain')).toBe(false);
  });

  it('does not throw when the content type is missing (issue #320)', () => {
    expect(isImageType(undefined)).toBe(false);
    expect(isImageType('')).toBe(false);
  });
});

describe('session thread', () => {
  it('loads the whole session and puts a run divider before each run', async () => {
    renderPanel();
    expect(await screen.findByText('Start with the login page')).toBeInTheDocument();
    expect(h.sessionHistory).toHaveBeenCalledWith('ses-1');
    expect(await screen.findByText(/^Full assessment, /)).toBeInTheDocument();
    expect(await screen.findByText(/^Retest, /)).toBeInTheDocument();
    expect(screen.getByText('Retest which finding?')).toBeInTheDocument();
  });

  it('sends an answer once when it is clicked twice, and again after a refusal', async () => {
    renderPanel();
    const chip = await screen.findByRole('button', { name: 'F-1' });
    h.send.mockClear();
    h.send.mockRejectedValueOnce(new Error('500'));
    fireEvent.click(chip);
    fireEvent.click(chip);
    expect(h.send).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(useToasts.getState().toasts.length).toBeGreaterThan(0));
    fireEvent.click(chip);
    expect(h.send).toHaveBeenCalledTimes(2);
  });

  it('takes an answer in another session while one is still being sent', async () => {
    const view = renderPanel();
    h.send.mockClear();
    h.send.mockReturnValueOnce(new Promise<never>(() => undefined));
    fireEvent.click(await screen.findByRole('button', { name: 'F-1' }));
    h.ui.activeSessionId = 'ses-2';
    try {
      view.rerender(panel());
      await waitFor(() => expect(h.sessionHistory).toHaveBeenCalledWith('ses-2'));
      fireEvent.click(await screen.findByRole('button', { name: 'F-1' }));
      expect(h.send).toHaveBeenCalledTimes(2);
    } finally {
      h.ui.activeSessionId = 'ses-1';
    }
  });

  it('still takes an answer after a blank option was clicked', async () => {
    const thread = await h.sessionHistory();
    h.sessionHistory.mockResolvedValueOnce(
      thread.map((m) => (m.id === 'm3' ? { ...m, options: [' ', 'F-1'] } : m)),
    );
    renderPanel();
    const chip = await screen.findByRole('button', { name: 'F-1' });
    h.send.mockClear();
    fireEvent.click(chip.previousElementSibling!);
    expect(h.send).not.toHaveBeenCalled();
    fireEvent.click(chip);
    expect(h.send).toHaveBeenCalledTimes(1);
  });

  it('keeps answer options of an older run inert and the selected run clickable', async () => {
    renderPanel();
    const option = (label: string) => screen.getByText(label).closest('button');
    await screen.findByText('Web only');
    expect(option('Web only')).toBeDisabled();
    expect(option('Everything')).toBeDisabled();
    expect(option('F-1')).toBeEnabled();
    expect(screen.getAllByText('Needs your answer')).toHaveLength(1);
  });

  it('shows the empty state only when the session has nothing else to show', async () => {
    h.sessionHistory.mockResolvedValueOnce([]);
    h.api.chat.history.mockResolvedValueOnce([]);
    h.api.runs.list.mockResolvedValueOnce([h.runs[0]!]);
    renderPanel();
    expect(await screen.findByText('The run is live. Where should it go?')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'The run is live. Where should it go?' })).toBeInTheDocument();
    expect(document.querySelector('[data-run-divider]')).toBeNull();
  });

  it('keeps older run dividers and reasons when the session has no messages but a live run', async () => {
    const failed: Run = {
      id: 'run-x', sessionId: 'ses-1', name: 'Broken', status: 'failed', phase: 'Recon',
      startedAt: '2026-12-01T12:00:00Z', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm',
      failureReason: 'execution backend unavailable: docker is down',
    };
    h.sessionHistory.mockResolvedValueOnce([]);
    h.api.chat.history.mockResolvedValueOnce([]);
    h.api.runs.list.mockResolvedValueOnce([h.runs[0]!, failed]);
    renderPanel();
    expect(await screen.findByText('Execution backend unavailable: docker is down')).toBeInTheDocument();
    expect(document.querySelector('[data-run-divider="run-x"]')).toHaveTextContent(/^Broken, /);
    expect(document.querySelector('[data-run-divider="run-2"]')).toHaveTextContent(/^Retest, /);
    expect(screen.getByText('The run is live. Where should it go?')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'The run is live. Where should it go?' })).toBeNull();
  });

  it('shows the no run panel when the session has no run', () => {
    h.ui.activeRunId = null;
    try {
      const { container } = renderPanel();
      expect(within(container).getByText('No run yet')).toBeInTheDocument();
    } finally {
      h.ui.activeRunId = 'run-2';
    }
  });
});

describe('run dividers', () => {
  const msgs = h.thread;
  const failed: Run = {
    id: 'run-x', sessionId: 'ses-1', name: 'Broken', status: 'failed', phase: 'Recon',
    startedAt: '2026-12-01T12:00:00Z', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm',
    failureReason: 'execution backend unavailable: docker is down',
  };

  it('places a run without messages at its chronological spot and restarts the next divider', () => {
    const rows = threadRows(msgs, [...h.runs, failed]);
    expect(rows.map((r) => (r.kind === 'empty' ? `empty:${r.run.id}` : `${r.message.id}:${r.divider}`))).toEqual([
      'm1:true',
      'm2:false',
      'empty:run-x',
      'm4:true',
      'm3:false',
    ]);
    expect(threadRows([], [failed]).map((r) => r.kind)).toEqual(['empty']);
  });

  it('explains an empty run in one quiet line', () => {
    expect(emptyRunLine(failed)).toBe('Execution backend unavailable: docker is down');
    expect(emptyRunLine({ ...failed, failureReason: null })).toBe('No messages in this run.');
    expect(emptyRunLine({ ...failed, status: 'stopped', failureReason: 'Stopped at the budget limit: the token budget ran out (100 tokens)' })).toBe(
      'Stopped at the budget limit: the token budget ran out (100 tokens)',
    );
    expect(emptyRunLine({ ...failed, status: 'stopped', failureReason: null })).toBe('No messages in this run.');
    expect(emptyRunLine({ ...failed, status: 'completed' })).toBe('No messages in this run.');
    expect(emptyRunLine({ ...failed, status: 'running' })).toBeNull();
  });

  it('finds the newest run by start time', () => {
    expect(newestRunId(h.runs)).toBe('run-2');
    expect(newestRunId([])).toBeNull();
  });

  it('starts a run at the top and wherever the run changes', () => {
    expect(msgs.map((_, i) => startsRun(msgs, i))).toEqual([true, false, true, false]);
  });

  it('names the run and its date, with a fallback for unknown runs', () => {
    expect(runDividerLabel(h.runs[1], msgs[0]!.ts)).toMatch(/^Full assessment, .+/);
    expect(runDividerLabel(undefined, msgs[0]!.ts)).toMatch(/^Earlier run, .+/);
  });
});

describe('run selection', () => {
  const failed: Run = {
    id: 'run-x', sessionId: 'ses-1', name: 'Broken', status: 'failed', phase: 'Recon',
    startedAt: '2026-12-01T12:00:00Z', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm',
    failureReason: 'execution backend unavailable: docker is down',
  };
  const scrollTo = vi.fn();
  let origRect = Element.prototype.getBoundingClientRect;
  let origScrollTo = Element.prototype.scrollTo;

  beforeEach(() => {
    origRect = Element.prototype.getBoundingClientRect;
    origScrollTo = Element.prototype.scrollTo;
    scrollTo.mockClear();
    Element.prototype.scrollTo = scrollTo as unknown as typeof Element.prototype.scrollTo;
    Element.prototype.getBoundingClientRect = function (this: Element) {
      const top = this.hasAttribute('data-run-divider') ? 300 : 100;
      return { top, bottom: top, left: 0, right: 0, width: 0, height: 0, x: 0, y: top, toJSON: () => ({}) };
    };
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', { configurable: true, get: () => 999 });
  });

  afterEach(() => {
    Element.prototype.getBoundingClientRect = origRect;
    Element.prototype.scrollTo = origScrollTo;
    delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight;
    h.ui.activeRunId = 'run-2';
    const i = h.runs.findIndex((r) => r.id === 'run-x');
    if (i >= 0) h.runs.splice(i, 1);
  });

  const placements = () => scrollTo.mock.calls.map((c) => c[0]).filter((o) => o?.behavior === 'auto');

  it('lands the newest run at the bottom', async () => {
    renderPanel();
    await screen.findByText(/^Retest, /);
    await waitFor(() => expect(placements()).toEqual([{ top: 999, behavior: 'auto' }]));
    expect(document.querySelector('[data-run-divider="run-2"]')).toHaveClass('text-text');
    expect(document.querySelector('[data-run-divider="run-1"]')).toHaveClass('text-faint');
  });

  it('scrolls an older selected run to its divider and marks it', async () => {
    h.ui.activeRunId = 'run-1';
    renderPanel();
    await screen.findByText(/^Full assessment, /);
    await waitFor(() => expect(placements()).toEqual([{ top: 184, behavior: 'auto' }]));
    expect(document.querySelector('[data-run-divider="run-1"]')).toHaveClass('text-text');
    expect(document.querySelector('[data-run-divider="run-2"]')).toHaveClass('text-faint');
  });

  it('scrolls only when the selection changes', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = () => (
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ChatPanel />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const view = render(tree());
    await screen.findByText(/^Retest, /);
    await waitFor(() => expect(placements()).toHaveLength(1));
    h.ui.activeRunId = 'run-1';
    view.rerender(tree());
    await waitFor(() => expect(placements()).toEqual([{ top: 999, behavior: 'auto' }, { top: 184, behavior: 'auto' }]));
    view.rerender(tree());
    await new Promise((r) => setTimeout(r, 20));
    expect(placements()).toHaveLength(2);
  });

  it('places the selected run once the scroller appears after the run loads late', async () => {
    const solo: Run = { ...h.runs[1]!, id: 'run-solo', name: 'Solo', status: 'completed' };
    let release: (r: Run) => void = () => {};
    h.ui.activeRunId = 'run-solo';
    h.sessionHistory.mockResolvedValueOnce([]);
    h.api.chat.history.mockResolvedValueOnce([]);
    h.api.runs.list.mockImplementation(async () => [solo]);
    h.api.runs.get.mockImplementationOnce(() => new Promise<Run>((r) => (release = r)) as never);
    try {
      renderPanel();
      expect(await screen.findByRole('heading', { name: 'What should the orchestrator do next?' })).toBeInTheDocument();
      expect(placements()).toEqual([]);
      await act(async () => release(solo));
      expect(await screen.findByText('No messages in this run.')).toBeInTheDocument();
      await waitFor(() => expect(placements()).toEqual([{ top: 999, behavior: 'auto' }]));
    } finally {
      h.api.runs.list.mockImplementation(async () => h.runs);
    }
  });

  it('scrolls back to the selected run when it is chosen again', async () => {
    h.ui.activeRunId = 'run-1';
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = () => (
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ChatPanel />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const view = render(tree());
    await waitFor(() => expect(placements()).toEqual([{ top: 184, behavior: 'auto' }]));
    h.ui.runReveal = { runId: 'run-1', n: 1 };
    try {
      view.rerender(tree());
      await waitFor(() =>
        expect(placements()).toEqual([
          { top: 184, behavior: 'auto' },
          { top: 184, behavior: 'auto' },
        ]),
      );
      view.rerender(tree());
      await new Promise((r) => setTimeout(r, 20));
      expect(placements()).toHaveLength(2);
    } finally {
      h.ui.runReveal = null;
    }
  });

  it('shows a failed run without messages as a divider and its reason', async () => {
    h.runs.push(failed);
    h.ui.activeRunId = 'run-x';
    renderPanel();
    expect(await screen.findByText('Execution backend unavailable: docker is down')).toBeInTheDocument();
    expect(document.querySelector('[data-run-divider="run-x"]')).toHaveTextContent(/^Broken, /);
    await waitFor(() => expect(placements()).toEqual([{ top: 184, behavior: 'auto' }]));
  });
});

async function composer() {
  renderPanel();
  await screen.findByText('Check the search box');
  return screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement;
}

function type(box: HTMLTextAreaElement, value: string) {
  fireEvent.change(box, { target: { value } });
}

function key(box: HTMLTextAreaElement, k: string) {
  fireEvent.keyDown(box, { key: k });
}

function optionNames() {
  return screen.queryAllByRole('option').map((o) => o.querySelector('span')?.textContent ?? '');
}

describe('loading the thread', () => {
  it('shows a spinner, not empty runs, while the history is still loading', async () => {
    let release: (m: ChatMessage[]) => void = () => {};
    let releaseRun: (m: ChatMessage[]) => void = () => {};
    h.sessionHistory.mockImplementationOnce(() => new Promise<ChatMessage[]>((r) => (release = r)));
    h.api.chat.history.mockImplementationOnce(() => new Promise<ChatMessage[]>((r) => (releaseRun = r)));
    renderPanel();
    expect(await screen.findByRole('status', { name: 'Loading messages' })).toBeInTheDocument();
    await act(async () => new Promise((r) => setTimeout(r, 50)));
    expect(screen.queryByText('No messages in this run.')).toBeNull();
    await act(async () => {
      release(h.thread);
      releaseRun([]);
    });
    expect(await screen.findByText('Check the search box')).toBeInTheDocument();
    expect(screen.queryByRole('status', { name: 'Loading messages' })).toBeNull();
  });
});

describe('draft', () => {
  it('keeps unsent text when the chat panel remounts', async () => {
    const box = await composer();
    type(box, 'half written note');
    cleanup();
    const again = await composer();
    expect(again.value).toBe('half written note');
  });

  it('keeps typing and the draft working when the browser cannot store it', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    try {
      const box = await composer();
      type(box, 'a very long draft');
      expect(box.value).toBe('a very long draft');
      expect(setItem).toHaveBeenCalled();
      cleanup();
      const again = await composer();
      expect(again.value).toBe('a very long draft');
    } finally {
      setItem.mockRestore();
    }
  });

  it('clears the saved draft once the message is sent', async () => {
    const box = await composer();
    type(box, 'send me');
    key(box, 'Enter');
    await waitFor(() => expect(h.send).toHaveBeenCalled());
    cleanup();
    const again = await composer();
    expect(again.value).toBe('');
  });
});

describe('the draft of each session', () => {
  const chip = () => screen.queryByRole('button', { name: 'Remove playbook SQL injection testing' });
  const priority = () => screen.getByRole('button', { name: 'Priority message' });
  const attach = (name: string) =>
    fireEvent.change(document.querySelector('input[type=file]')!, { target: { files: [new File(['x'], name)] } });
  const open = async () => {
    const { rerender } = renderPanel();
    const box = (await screen.findByRole('textbox', { name: 'Message' })) as HTMLTextAreaElement;
    const goTo = (sessionId: string) => {
      h.ui.activeSessionId = sessionId;
      rerender(panel());
    };
    return { box, goTo };
  };
  const fill = async (box: HTMLTextAreaElement) => {
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/sql');
    key(box, 'Enter');
    fireEvent.click(priority());
    attach('scope.txt');
    await screen.findByText('scope.txt');
    type(box, 'test the login form');
  };

  afterEach(() => {
    h.ui.activeSessionId = 'ses-1';
  });

  const sendWithFile = async (box: HTMLTextAreaElement) => {
    let reject: (err: unknown) => void = () => undefined;
    h.send.mockImplementationOnce(
      () =>
        new Promise<ChatMessage>((_, no) => {
          reject = no;
        }),
    );
    attach('scope.txt');
    await screen.findByText('scope.txt');
    type(box, 'first try');
    await act(async () => {
      await Promise.all(h.api.files.attach.mock.results.map((r) => r.value));
    });
    key(box, 'Enter');
    expect(h.send.mock.calls.at(-1)?.[2]).toMatchObject({ attachments: [{ fileId: 'f-scope.txt' }] });
    return (err: unknown) => reject(err);
  };

  it('gets the files of a rejected message back when nothing new was written', async () => {
    const { box } = await open();
    const reject = await sendWithFile(box);
    expect(screen.queryByText('scope.txt')).toBeNull();
    reject({ detail: 'nope' });
    await vi.waitFor(() => expect(box.value).toBe('first try'));
    expect(screen.getByText('scope.txt')).toBeInTheDocument();
  });

  it('does not add the files of a rejected message to a newer draft', async () => {
    const { box } = await open();
    const reject = await sendWithFile(box);
    type(box, 'second thought');
    reject({ detail: 'nope' });
    await vi.waitFor(() => expect(useToasts.getState().toasts.map((x) => x.title)).toContain('nope'));
    expect(box.value).toBe('second thought');
    expect(screen.queryByText('scope.txt')).toBeNull();
  });

  it('stays with its session', async () => {
    const { box, goTo } = await open();
    await fill(box);

    goTo('ses-2');
    expect(box.value).toBe('');
    expect(chip()).toBeNull();
    expect(screen.queryByText('scope.txt')).toBeNull();
    expect(priority()).toHaveAttribute('aria-pressed', 'false');
    type(box, 'hello');
    key(box, 'Enter');
    await waitFor(() => expect(h.send).toHaveBeenCalledWith('run-2', 'hello', {}));

    goTo('ses-1');
    expect(box.value).toBe('test the login form');
    expect(chip()).toBeInTheDocument();
    expect(screen.getByText('scope.txt')).toBeInTheDocument();
    expect(priority()).toHaveAttribute('aria-pressed', 'true');
  });

  it('is there again after the chat was closed', async () => {
    const { box } = await open();
    await fill(box);
    cleanup();
    const again = await open();
    expect(again.box.value).toBe('test the login form');
    expect(chip()).toBeInTheDocument();
    expect(screen.getByText('scope.txt')).toBeInTheDocument();
    expect(priority()).toHaveAttribute('aria-pressed', 'true');
  });

  it('gets a file whose upload ends after the switch', async () => {
    let finish: (att: ChatAttachment) => void = () => undefined;
    h.api.files.attach.mockReturnValueOnce(new Promise((yes) => { finish = yes; }));
    const { box, goTo } = await open();
    attach('scope.txt');
    goTo('ses-2');
    await act(async () => finish({ fileId: 'f-1', filename: 'scope.txt', contentType: 'text/plain', size: 1 }));
    expect(screen.queryByText('scope.txt')).toBeNull();
    goTo('ses-1');
    type(box, 'see the file');
    key(box, 'Enter');
    await waitFor(() => expect(h.send).toHaveBeenCalled());
    expect(h.send.mock.calls[0]![2]).toMatchObject({ attachments: [{ fileId: 'f-1' }] });
  });

  it('comes back in its session when the send is rejected after the switch', async () => {
    let reject: (err: unknown) => void = () => undefined;
    h.send.mockImplementationOnce(() => new Promise<ChatMessage>((_, no) => { reject = no; }));
    const { box, goTo } = await open();
    await fill(box);
    key(box, 'Enter');
    goTo('ses-2');
    await act(async () => reject({ detail: 'nope' }));
    expect(box.value).toBe('');
    expect(chip()).toBeNull();
    expect(screen.queryByText('scope.txt')).toBeNull();
    expect(priority()).toHaveAttribute('aria-pressed', 'false');

    goTo('ses-1');
    expect(box.value).toBe('test the login form');
    expect(chip()).toBeInTheDocument();
    expect(screen.getByText('scope.txt')).toBeInTheDocument();
    expect(priority()).toHaveAttribute('aria-pressed', 'true');
  });
});

describe('voice status', () => {
  it('stays in the page when the first message moves the composer and then fails', async () => {
    const solo: Run = { ...h.runs[1]!, id: 'run-solo', name: 'Solo', status: 'running' };
    const before = h.ui.activeRunId;
    h.ui.activeRunId = 'run-solo';
    h.sessionHistory.mockResolvedValueOnce([]);
    h.api.chat.history.mockResolvedValueOnce([]);
    h.api.runs.list.mockImplementation(async () => [solo]);
    h.api.runs.get.mockResolvedValueOnce(solo as never);
    const heading = () => screen.queryByRole('heading', { name: 'The run is live. Where should it go?' });
    voiceHook.shown = { state: 'working' };
    try {
      renderPanel();
      await waitFor(() => expect(heading()).toBeInTheDocument());
      const status = screen.getByText('Transcribing your voice message', { selector: '[role="status"]' });
      const att: ChatAttachment = { fileId: 'f-voice', filename: 'voice.wav', contentType: 'audio/wav', size: 10, voice: true };
      let refuse: (err: Error) => void = () => undefined;
      h.send.mockImplementationOnce(() => new Promise<never>((_, no) => (refuse = no)));
      let sent: Promise<void> | void;
      act(() => {
        sent = voiceHook.onSend!('check the login page', att);
      });
      expect(heading()).toBeNull();
      voiceHook.shown = { state: 'failed', error: 'The message was not sent.' };
      await act(async () => {
        refuse(new Error('500'));
        await Promise.resolve(sent).catch(() => undefined);
      });
      expect(heading()).toBeInTheDocument();
      expect(status).toBeInTheDocument();
      expect(status).toHaveTextContent('The message was not sent.');
    } finally {
      voiceHook.shown = {};
      h.ui.activeRunId = before;
      h.api.runs.list.mockImplementation(async () => h.runs);
    }
  });
});

describe('read aloud', () => {
  it('stops reading aloud when a voice message is sent, after sending it', async () => {
    const real = useReadAloud.getState().stop;
    const order: string[] = [];
    const stop = vi.fn(() => order.push('stop'));
    h.send.mockImplementationOnce(async (runId: string, text: string) => {
      order.push('send');
      return { id: 'v-1', runId, role: 'operator', text, ts: '2026-12-02T10:05:00Z' } as ChatMessage;
    });
    useReadAloud.setState({ stop });
    try {
      await composer();
      const att: ChatAttachment = { fileId: 'f-voice', filename: 'voice.wav', contentType: 'audio/wav', size: 10, voice: true };
      await act(async () => {
        await voiceHook.onSend!('check the login page', att);
      });
      expect(order).toEqual(['send', 'stop']);
    } finally {
      useReadAloud.setState({ stop: real });
    }
  });

  it('still sends the message when the browser cannot store settings', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    try {
      useReadAloud.setState({ current: { id: 'x', status: 'playing' } });
      const box = await composer();
      type(box, 'send anyway');
      key(box, 'Enter');
      await waitFor(() => expect(h.send).toHaveBeenCalledWith('run-2', 'send anyway', expect.anything()));
      expect(useReadAloud.getState().current).toBeNull();
    } finally {
      setItem.mockRestore();
    }
  });

  it('stops reading aloud when the operator sends a message', async () => {
    const real = useReadAloud.getState().stop;
    const stop = vi.fn();
    useReadAloud.setState({ stop });
    try {
      const box = await composer();
      type(box, 'next step');
      key(box, 'Enter');
      expect(stop).toHaveBeenCalledTimes(1);
    } finally {
      useReadAloud.setState({ stop: real });
    }
  });
});

describe('add context menu', () => {
  it('loads findings and loot only once it is opened', async () => {
    h.api.findings.list.mockClear();
    h.api.loot.list.mockClear();
    h.api.findings.list.mockResolvedValue([
      { id: 'f-1', title: 'SQL injection in login', severity: 'high', location: '/login' },
    ] as never);
    h.api.loot.list.mockResolvedValue([{ id: 'l-1', kind: 'password', label: 'admin login', value: 'x' }] as never);
    try {
      await composer();
      expect(h.api.findings.list).not.toHaveBeenCalled();
      expect(h.api.loot.list).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'Add context' }));
      fireEvent.click(await screen.findByRole('button', { name: /Reference a finding\s*1/ }));
      expect(screen.getByRole('button', { name: /SQL injection in login/ })).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Findings' }));
      fireEvent.click(await screen.findByRole('button', { name: /Reference loot\s*1/ }));
      expect(screen.getByRole('button', { name: /admin login/ })).toBeInTheDocument();
    } finally {
      h.api.findings.list.mockResolvedValue([]);
      h.api.loot.list.mockResolvedValue([]);
    }
  });
});

describe('slash menu', () => {
  it('opens on a slash with commands and playbooks for the session kind', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    const list = screen.getByRole('listbox');
    expect(within(list).getByRole('group', { name: 'Commands' })).toBeInTheDocument();
    expect(within(list).getByRole('group', { name: 'Playbooks' })).toBeInTheDocument();
    const names = optionNames();
    expect(names.some((n) => n.startsWith('/pause'))).toBe(true);
    expect(names.some((n) => n.startsWith('/stop'))).toBe(true);
    expect(names.some((n) => n.startsWith('/resume'))).toBe(false);
    expect(names.some((n) => n.includes('secrets-and-credentials'))).toBe(false);
    expect(names.some((n) => n.includes('turned-off'))).toBe(false);
    expect(box).toHaveAttribute('aria-controls', list.id);
    expect(box).toHaveAttribute('aria-activedescendant', screen.getAllByRole('option')[0]!.id);
  });

  it('filters by prefix then substring as the operator types', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/sql');
    expect(optionNames()).toEqual(['/sql-injection-testing']);
    type(box, '/s');
    expect(optionNames()).toEqual([
      '/sql-injection-testing',
      '/cross-site-scripting-testing',
      '/settings',
      '/stop',
      '/playbooks',
      '/pause',
    ]);
  });

  it('moves the active option with the arrow keys', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    const options = screen.getAllByRole('option');
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    key(box, 'ArrowDown');
    expect(screen.getAllByRole('option')[1]).toHaveAttribute('aria-selected', 'true');
    expect(box).toHaveAttribute('aria-activedescendant', options[1]!.id);
    key(box, 'ArrowUp');
    key(box, 'ArrowUp');
    expect(screen.getAllByRole('option')[options.length - 1]).toHaveAttribute('aria-selected', 'true');
  });

  it('accepts a playbook on Enter without sending, then sends it with the message', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/sql');
    key(box, 'Enter');
    expect(h.send).not.toHaveBeenCalled();
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove playbook SQL injection testing' })).toBeInTheDocument();
    expect(box.value).toBe('');
    type(box, '/xss');
    type(box, '/cross');
    key(box, 'Tab');
    type(box, 'test the login form');
    key(box, 'Enter');
    expect(h.send).toHaveBeenCalledWith('run-2', 'test the login form', {
      playbooks: ['SQL injection testing', 'Cross-site scripting testing'],
    });
    expect(screen.queryByRole('button', { name: /Remove playbook/ })).not.toBeInTheDocument();
  });

  it('accepts a playbook by click and removes it from its chip', async () => {
    const box = await composer();
    type(box, '/');
    fireEvent.click(await screen.findByRole('option', { name: /cross-site-scripting-testing/ }));
    const remove = screen.getByRole('button', { name: 'Remove playbook Cross-site scripting testing' });
    fireEvent.click(remove);
    type(box, 'go');
    key(box, 'Enter');
    expect(h.send).toHaveBeenCalledWith('run-2', 'go', {});
  });

  it('runs a built in command and clears its token', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/pause');
    key(box, 'Enter');
    expect(h.send).not.toHaveBeenCalled();
    await vi.waitFor(() => expect(h.api.runs.pause).toHaveBeenCalledWith('run-2'));
    expect(box.value).toBe('');
  });

  it('toggles priority from the menu', async () => {
    const box = await composer();
    type(box, '/priority');
    await screen.findByRole('option', { name: /priority/ });
    key(box, 'Enter');
    expect(screen.getByRole('button', { name: 'Priority message' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('closes on Escape and then sends the text as a plain message', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/stop');
    key(box, 'Escape');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    expect(box).not.toHaveAttribute('aria-activedescendant');
    key(box, 'Enter');
    expect(h.api.runs.stop).not.toHaveBeenCalled();
    expect(h.send).toHaveBeenCalledWith('run-2', '/stop', {});
  });

  it('does not open for a path, a URL or a slash mid sentence', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    for (const value of ['/etc/passwd', 'look at https://t/a', 'try /st']) {
      type(box, value);
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    }
    type(box, '/etc/passwd is readable');
    key(box, 'Enter');
    expect(h.send).toHaveBeenCalledWith('run-2', '/etc/passwd is readable', {});
  });

  it('closes when nothing matches so Enter sends', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/zzz');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
    key(box, 'Enter');
    expect(h.send).toHaveBeenCalledWith('run-2', '/zzz', {});
  });

  it('shows only commands when the playbooks cannot load', async () => {
    h.api.skills.list.mockRejectedValueOnce(new Error('down'));
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /pause/ });
    expect(screen.queryByRole('group', { name: 'Playbooks' })).not.toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Commands' })).toBeInTheDocument();
  });

  it('labels a sent message with its playbooks', async () => {
    renderPanel();
    expect(await screen.findByText('Playbook: SQL injection testing')).toBeInTheDocument();
  });

  it('stops at the playbook limit and says why', async () => {
    const many = Array.from({ length: 9 }, (_, i) => ({
      ...h.skills[0]!,
      name: `Extra playbook ${i + 1}`,
    }));
    h.api.skills.list.mockResolvedValueOnce(many);
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /extra-playbook-9/ });
    for (let i = 1; i <= 9; i++) {
      type(box, `/extra-playbook-${i}`);
      key(box, 'Enter');
    }
    expect(screen.getAllByRole('button', { name: /Remove playbook/ })).toHaveLength(8);
    expect(screen.queryByRole('button', { name: 'Remove playbook Extra playbook 9' })).not.toBeInTheDocument();
    expect(useToasts.getState().toasts.map((x) => x.title)).toContain(
      'A message can carry up to 8 playbooks. Remove one to add another.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Remove playbook Extra playbook 1' }));
    type(box, '/extra-playbook-9');
    key(box, 'Enter');
    expect(screen.getByRole('button', { name: 'Remove playbook Extra playbook 9' })).toBeInTheDocument();
  });

  it('leaves focus in the new run dialog after /new-run', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    box.focus();
    type(box, '/new-run');
    key(box, 'Enter');
    expect(await screen.findByText('New run')).toBeInTheDocument();
    expect(document.activeElement).toBe(screen.getByLabelText(/^Name/));
    expect(box.value).toBe('');
    expect(h.send).not.toHaveBeenCalled();
  });

  it('does not send or accept while an IME composition is confirmed', async () => {
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/sql');
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    expect(screen.queryByRole('button', { name: /Remove playbook/ })).not.toBeInTheDocument();
    type(box, 'konnichiwa');
    fireEvent.keyDown(box, { key: 'Enter', isComposing: true });
    fireEvent.keyDown(box, { key: 'Enter', keyCode: 229 });
    expect(h.send).not.toHaveBeenCalled();
    key(box, 'Enter');
    expect(h.send).toHaveBeenCalledWith('run-2', 'konnichiwa', {});
  });

  it('restores the draft and chips when the send is rejected', async () => {
    h.send.mockRejectedValueOnce({ detail: 'Unknown playbook: SQL injection testing' });
    const box = await composer();
    type(box, '/');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    type(box, '/sql');
    key(box, 'Enter');
    fireEvent.click(screen.getByRole('button', { name: 'Priority message' }));
    type(box, 'test the login form');
    key(box, 'Enter');
    await vi.waitFor(() => expect(box.value).toBe('test the login form'));
    expect(screen.getByRole('button', { name: 'Remove playbook SQL injection testing' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Priority message' })).toHaveAttribute('aria-pressed', 'true');
    expect(useToasts.getState().toasts.map((x) => x.title)).toContain('Unknown playbook: SQL injection testing');
  });

  it('keeps a newer draft when an older send is rejected', async () => {
    let reject: (err: unknown) => void = () => undefined;
    h.send.mockImplementationOnce(
      () =>
        new Promise<ChatMessage>((_, no) => {
          reject = no;
        }),
    );
    const box = await composer();
    type(box, 'first try');
    key(box, 'Enter');
    expect(box.value).toBe('');
    type(box, 'second thought');
    reject({ detail: 'nope' });
    await vi.waitFor(() => expect(useToasts.getState().toasts.map((x) => x.title)).toContain('nope'));
    expect(box.value).toBe('second thought');
  });
});

describe('a message refused after leaving its session', () => {
  afterEach(() => {
    h.ui.activeSessionId = 'ses-1';
  });

  function holdSend() {
    let reject: (err: unknown) => void = () => undefined;
    h.send.mockImplementationOnce(() => new Promise<ChatMessage>((_, no) => (reject = no)));
    return () => act(async () => reject({ detail: 'nope' }));
  }

  function openPanel() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = () => (
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ChatPanel />
        </MemoryRouter>
      </QueryClientProvider>
    );
    const view = render(tree());
    return {
      ...view,
      go: (id: string) => {
        h.ui.activeSessionId = id;
        view.rerender(tree());
      },
    };
  }

  const box = () => screen.findByRole<HTMLTextAreaElement>('textbox', { name: 'Message' });

  it('keeps the playbooks of the first refusal when a second message is refused too', async () => {
    const refuseFirst = holdSend();
    const { go } = openPanel();
    type(await box(), '/sql');
    await screen.findByRole('option', { name: /sql-injection-testing/ });
    key(await box(), 'Enter');
    type(await box(), 'test the login form');
    key(await box(), 'Enter');
    const refuseSecond = holdSend();
    type(await box(), 'and the search box');
    key(await box(), 'Enter');

    go('ses-2');
    await refuseFirst();
    await refuseSecond();
    go('ses-1');
    await waitFor(async () => expect((await box()).value).toBe('test the login form'));
    expect(screen.getByRole('button', { name: 'Remove playbook SQL injection testing' })).toBeInTheDocument();
  });

  it('is kept when the chat was closed before the answer', async () => {
    const refuse = holdSend();
    const { unmount } = openPanel();
    type(await box(), 'look at the export');
    key(await box(), 'Enter');
    unmount();
    await refuse();
    openPanel();
    expect((await box()).value).toBe('look at the export');
  });
});

describe('viewing an earlier run while another run is live', () => {
  beforeEach(() => {
    h.ui.activeRunId = 'run-1';
  });
  afterEach(() => {
    h.ui.activeRunId = 'run-2';
  });

  it('sends steers to the live run and says so', async () => {
    renderPanel();
    await screen.findByText('Check the search box');
    expect(screen.getByTestId('viewing-older-run')).toHaveTextContent(
      'You are viewing an earlier run. Messages and run controls go to the live run, Retest.',
    );
    const box = screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement;
    expect(box).toHaveAttribute('placeholder', 'Steer the live run...');
    fireEvent.change(box, { target: { value: 'go deeper on search' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(h.send).toHaveBeenCalled());
    expect(h.send.mock.calls[0]![0]).toBe('run-2');
  });

  it('keeps the live run question answerable and the viewed run marked', async () => {
    renderPanel();
    await screen.findByText('Web only');
    expect(screen.getByText('F-1').closest('button')).toBeEnabled();
    expect(screen.getByText('Web only').closest('button')).toBeDisabled();
    expect(document.querySelector('[data-run-divider="run-1"]')).toHaveAttribute('aria-current', 'true');
  });

  it('points the pause and stop commands at the live run', async () => {
    renderPanel();
    await screen.findByText('Check the search box');
    const box = screen.getByRole('textbox', { name: 'Message' }) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: '/pause' } });
    expect(await screen.findByText('Pause the live run')).toBeInTheDocument();
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(h.api.runs.pause).toHaveBeenCalled());
    expect(h.api.runs.pause.mock.calls[0]![0]).toBe('run-2');
  });
});

describe('jumping to a waiting question', () => {
  const ui = h.ui;
  let origScrollTo = Element.prototype.scrollTo;

  beforeEach(() => {
    origScrollTo = Element.prototype.scrollTo;
  });

  afterEach(() => {
    Element.prototype.scrollTo = origScrollTo;
    ui.questionHandled.mockClear();
    ui.questionFocus = null;
    ui.activeRunId = 'run-2';
    delete h.runs[0]!.waitingForOperator;
    const added = h.thread.findIndex((m) => m.id === 'm5');
    if (added >= 0) h.thread.splice(added, 1);
  });

  it('scrolls the asked question into view and highlights it', async () => {
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    ui.questionFocus = { messageId: 'm2', n: 1 };
    renderPanel();
    await screen.findByText('Which scope first?');
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalledWith({ block: 'center', behavior: 'smooth' }));
    const row = document.querySelector('[data-msg-id="m2"]');
    expect(scrollIntoView.mock.instances[0]).toBe(row);
    expect(row?.querySelector('.q-flash')).not.toBeNull();
    expect(ui.questionHandled).toHaveBeenCalledWith(1);
  });

  it('keeps the question in view instead of placing an older selected run', async () => {
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    const scrollTo = vi.fn();
    Element.prototype.scrollTo = scrollTo as unknown as typeof Element.prototype.scrollTo;
    ui.activeRunId = 'run-1';
    ui.questionFocus = { messageId: 'm3', n: 2 };
    renderPanel();
    await screen.findByText('Retest which finding?');
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalled());
    expect(scrollIntoView.mock.instances[0]).toBe(document.querySelector('[data-msg-id="m3"]'));
    expect(scrollTo.mock.calls.filter((c) => c[0]?.behavior === 'auto')).toEqual([]);
  });

  it('drops a request for a message the chat does not have', async () => {
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    ui.questionFocus = { messageId: 'gone', n: 3 };
    renderPanel();
    await screen.findByText('Which scope first?');
    await waitFor(() => expect(ui.questionHandled).toHaveBeenCalledWith(3));
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it('shows the time as well as the date on a message from an earlier day', async () => {
    renderPanel();
    await screen.findByText('Which scope first?');
    const row = document.querySelector('[data-msg-id="m2"]') as HTMLElement;
    const at = '2026-12-01T09:02:00Z';
    const time = new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    expect(within(row).getByText(`${shortDate(at)}, ${time}`)).toBeInTheDocument();
  });

  it('marks a question without options as needing an answer while the run waits on it', async () => {
    h.thread.push({ id: 'm5', runId: 'run-2', role: 'assistant', text: 'Which host first?', ts: '2026-12-02T10:02:00Z' });
    h.runs[0]!.waitingForOperator = { messageId: 'm5', askedAt: '2026-12-02T10:02:00Z', question: 'Which host first?' };
    renderPanel();
    await screen.findByText('Which host first?');
    const row = document.querySelector('[data-msg-id="m5"]') as HTMLElement;
    await waitFor(() => expect(within(row).getByText('Needs your answer')).toBeInTheDocument());
  });
});

describe('knowledge used by a run', () => {
  const entry = (id: string, source: string | null = 'run') => ({ id, text: `Lesson ${id}`, category: 'technique', source });
  const used = (id: string, runId: string, ts: string, ...entries: ReturnType<typeof entry>[]): EventMsg => ({
    id, runId, ts, source: 'web', type: 'knowledge', text: JSON.stringify({ stage: 'plan', objective: 'o', entries }),
  });

  it('shows a compact line that opens to the entries, each linking to the knowledge page', async () => {
    h.api.events.sessionHistory.mockResolvedValueOnce([
      used('k-2', 'run-2', '2026-12-02T10:00:20Z', entry('ke-2'), entry('ke-3', null)),
      used('k-1', 'run-2', '2026-12-02T10:00:10Z', entry('ke-1'), entry('ke-2')),
    ]);
    renderPanel();
    const line = await screen.findByRole('button', { name: 'Used 3 knowledge entries' });
    expect(h.api.events.sessionHistory).toHaveBeenCalledWith('ses-1', { type: 'knowledge' });
    expect(line).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Lesson ke-1')).toBeNull();
    fireEvent.click(line);
    expect(screen.getByText('Lesson ke-1').closest('a')).toHaveAttribute('href', '/knowledge?tab=knowledge&entry=ke-1');
    expect(screen.getAllByText('technique, learned from a run')).toHaveLength(2);
    expect(screen.getByText('technique, written by the operator')).toBeInTheDocument();
    expect(document.querySelectorAll('[data-run-divider="run-2"]')).toHaveLength(1);
  });

  it('adds a line when the live run looks something up', async () => {
    const listeners = new Set<(e: EventMsg) => void>();
    const push = (e: EventMsg) => listeners.forEach((cb) => cb(e));
    h.api.events.subscribe.mockImplementation(((_run: string, cb: (e: EventMsg) => void) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    }) as never);
    try {
      renderPanel();
      await screen.findByText('Retest which finding?');
      act(() => push(used('k-9', 'run-2', '2026-12-02T10:02:00Z', entry('ke-1'))));
      expect(await screen.findByRole('button', { name: 'Used 1 knowledge entry' })).toBeInTheDocument();
    } finally {
      h.api.events.subscribe.mockImplementation(() => () => undefined);
    }
  });

  it('follows the bottom when a line arrives, unless the operator scrolled up', async () => {
    const listeners: Array<(e: EventMsg) => void> = [];
    const push = (e: EventMsg) => listeners.forEach((cb) => cb(e));
    h.api.events.subscribe.mockImplementation(((_run: string, cb: (e: EventMsg) => void) => {
      listeners.push(cb);
      return () => undefined;
    }) as never);
    const scrollTo = vi.fn();
    const original = Element.prototype.scrollTo;
    Element.prototype.scrollTo = scrollTo as unknown as typeof Element.prototype.scrollTo;
    try {
      renderPanel();
      const scroller = (await screen.findByText('Retest which finding?')).closest('.overflow-auto')!;
      await waitFor(() => expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'auto' })));
      scrollTo.mockClear();
      act(() => push(used('k-9', 'run-2', '2026-12-02T10:02:00Z', entry('ke-1'))));
      await screen.findByRole('button', { name: 'Used 1 knowledge entry' });
      expect(scrollTo).toHaveBeenCalledWith(expect.objectContaining({ behavior: 'smooth' }));

      Object.defineProperty(scroller, 'scrollHeight', { configurable: true, value: 5000 });
      fireEvent.scroll(scroller);
      scrollTo.mockClear();
      act(() => push(used('k-10', 'run-2', '2026-12-02T10:03:00Z', entry('ke-2'))));
      await screen.findByRole('button', { name: 'Used 2 knowledge entries' });
      expect(scrollTo).not.toHaveBeenCalled();
    } finally {
      Element.prototype.scrollTo = original;
      h.api.events.subscribe.mockImplementation(() => () => undefined);
    }
  });

  it('keeps each line inside its own run and moves the divider above an opening line', () => {
    const use = (id: string, runId: string, ts: string) => ({ id, runId, ts, objective: '', entries: [entry(id)] });
    const rows = withKnowledge(threadRows(h.thread, h.runs), [
      use('a', 'run-1', '2026-12-01T09:01:30Z'),
      use('b', 'run-1', '2026-12-01T09:01:40Z'),
      use('c', 'run-2', '2026-12-02T10:00:10Z'),
      use('d', 'run-gone', '2026-12-02T10:00:10Z'),
    ]);
    expect(
      rows.map((r) =>
        r.kind === 'knowledge' ? `${r.uses.map((u) => u.id).join('+')}:${r.divider}` : r.kind === 'message' ? `${r.message.id}:${r.divider}` : r.kind,
      ),
    ).toEqual(['m1:true', 'a+b:false', 'm2:false', 'c:true', 'm4:false', 'm3:false']);
  });
});

describe('inline approvals in chat', () => {
  const pendingApproval = {
    id: 'ie-1',
    runId: 'run-2',
    sessionId: 'ses-1',
    toolName: 'shell_exec',
    arguments: { shellId: 'sh-1', command: 'id' },
    status: 'pending' as const,
    createdAt: '2026-12-02T10:02:00Z',
  };

  afterEach(() => {
    h.api.interceptions.listEvents.mockReset().mockResolvedValue([]);
    h.api.interceptions.decideEvent.mockReset().mockResolvedValue({});
    h.sessionHistory.mockResolvedValue(h.thread);
    h.ui.approvalFocus = null;
    h.ui.approvalHandled.mockClear();
  });

  it('shows the pending approval in chat even on an empty run, hides Thinking, and sends Approve all for this run', async () => {
    h.sessionHistory.mockResolvedValue([]);
    h.api.interceptions.listEvents.mockResolvedValue([pendingApproval] as never);
    h.api.interceptions.decideEvent.mockResolvedValue({ ...pendingApproval, status: 'approved' } as never);
    renderPanel();

    const card = (await screen.findByText('Waiting for approval')).closest('[data-approval-id="ie-1"]') as HTMLElement;
    expect(card).toBeInTheDocument();
    expect(within(card).getByText('shell_exec')).toBeInTheDocument();
    expect(within(card).getByText('id')).toBeInTheDocument();
    expect(screen.queryByText('Thinking')).toBeNull();

    fireEvent.click(within(card).getByRole('button', { name: 'Approve all of this kind for this run' }));
    await waitFor(() =>
      expect(h.api.interceptions.decideEvent).toHaveBeenCalledWith('ses-1', 'ie-1', {
        status: 'approved',
        approveToolForRun: true,
      }),
    );
  });

  it('scrolls and highlights the targeted approval card when approvalFocus is set', async () => {
    const scrollIntoView = vi.fn();
    const orig = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scrollIntoView;
    h.api.interceptions.listEvents.mockResolvedValue([pendingApproval] as never);
    h.ui.approvalFocus = { eventId: 'ie-1', n: 7 };
    try {
      renderPanel();
      await screen.findByText('Waiting for approval');
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalledWith({ block: 'center', behavior: 'smooth' }));
      const card = document.querySelector('[data-approval-id="ie-1"]');
      expect(card).toHaveClass('q-flash');
      expect(h.ui.approvalHandled).toHaveBeenCalledWith(7);
    } finally {
      Element.prototype.scrollIntoView = orig;
    }
  });

  it('waits for fresh data before giving up on an approval that is not in the cached list', async () => {
    const scrollIntoView = vi.fn();
    const orig = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scrollIntoView;
    const key = ['interception-events', 'ses-1', 'pending'];
    try {
      const view = renderPanel();
      await waitFor(() => expect(qc.getQueryData(key)).toEqual([]));
      let answer: (events: unknown[]) => void = () => undefined;
      h.api.interceptions.listEvents.mockImplementation(
        () => new Promise((resolve) => { answer = resolve as typeof answer; }) as never,
      );
      h.ui.approvalFocus = { eventId: 'ie-1', n: 21 };
      view.rerender(panel());
      expect(h.ui.approvalHandled).not.toHaveBeenCalled();

      await act(async () => answer([pendingApproval]));
      await waitFor(() => expect(h.ui.approvalHandled).toHaveBeenCalledWith(21));
      expect(scrollIntoView).toHaveBeenCalledWith({ block: 'center', behavior: 'smooth' });
      expect(document.querySelector('[data-approval-id="ie-1"]')).toHaveClass('q-flash');
    } finally {
      Element.prototype.scrollIntoView = orig;
    }
  });

  it('drops the focus request once fresh data shows the call is already decided', async () => {
    const view = renderPanel();
    await waitFor(() => expect(qc.getQueryData(['interception-events', 'ses-1', 'pending'])).toEqual([]));
    h.ui.approvalFocus = { eventId: 'ie-gone', n: 22 };
    view.rerender(panel());
    await waitFor(() => expect(h.ui.approvalHandled).toHaveBeenCalledWith(22));
  });
});

describe('replies for screen readers', () => {
  const listeners = new Set<(m: ChatMessage) => void>();
  const push = (m: ChatMessage) => act(() => listeners.forEach((cb) => cb(m)));
  const reply = (id: string, text: string, extra: Partial<ChatMessage> = {}): ChatMessage => ({
    id, runId: 'run-2', role: 'assistant', text, ts: '2026-12-02T10:06:00Z', ...extra,
  });
  const announcer = () => screen.getByTestId('reply-announcer');

  beforeEach(() => {
    h.api.chat.subscribe.mockImplementation(((_run: string, cb: (m: ChatMessage) => void) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    }) as never);
  });

  afterEach(() => {
    listeners.clear();
    h.api.chat.subscribe.mockImplementation(() => () => undefined);
    h.ui.activeRunId = 'run-2';
    h.ui.activeSessionId = 'ses-1';
  });

  it('announces a reply that arrives, not the messages that were already there', async () => {
    renderPanel();
    await screen.findByText('Retest which finding?');
    expect(announcer()).toHaveAttribute('aria-live', 'polite');
    expect(announcer()).toBeEmptyDOMElement();
    push(reply('r1', 'Found an open port.'));
    expect(announcer()).toHaveTextContent(/^Found an open port\.$/);
    push(reply('r2', 'It runs nginx.', { ts: '2026-12-02T10:07:00Z' }));
    expect(announcer()).toHaveTextContent(/^It runs nginx\.$/);
  });

  it('announces the same text again when a second reply repeats it', async () => {
    renderPanel();
    await screen.findByText('Retest which finding?');
    push(reply('r1', 'Done.'));
    const first = announcer().firstChild;
    push(reply('r2', 'Done.', { ts: '2026-12-02T10:07:00Z' }));
    expect(announcer()).toHaveTextContent(/^Done\.$/);
    expect(announcer().firstChild).not.toBe(first);
  });

  it('stays quiet for operator messages, and keeps the reply when a planning card follows it', async () => {
    renderPanel();
    await screen.findByText('Retest which finding?');
    push(reply('o1', 'Try the login page', { role: 'operator' }));
    expect(announcer()).toBeEmptyDOMElement();
    push(reply('r1', 'I set the target.'));
    const values = { name: 'Acme', kind: 'network', scope: [], targets: [], exclusions: [], servers: [] };
    push(reply('c1', '', { card: { type: 'start', summary: '', values } as unknown as ChatMessage['card'] }));
    expect(announcer()).toHaveTextContent('I set the target.');
    push(reply('c2', 'The model did not answer', { card: { type: 'retry' } }));
    expect(announcer()).toHaveTextContent('The model did not answer');
  });

  it('announces a reply without its markdown', async () => {
    renderPanel();
    await screen.findByText('Retest which finding?');
    push(reply('r1', '**Open** port on [host](http://x.test/a)'));
    expect(announcer()).toHaveTextContent(/^Open port on host$/);
  });

  it('still announces replies when the earlier messages could not be loaded', async () => {
    h.sessionHistory.mockRejectedValueOnce(new Error('500'));
    renderPanel();
    await screen.findByText('Retest which finding?');
    expect(announcer()).toBeEmptyDOMElement();
    push(reply('r1', 'Found an open port.'));
    expect(announcer()).toHaveTextContent('Found an open port.');
  });

  it('is already there when the first reply reaches an empty chat', async () => {
    h.sessionHistory.mockResolvedValueOnce([]);
    h.api.chat.history.mockResolvedValueOnce([]);
    renderPanel();
    await waitFor(() => expect(listeners.size).toBeGreaterThan(0));
    await screen.findByText('The run is live. Where should it go?');
    const region = announcer();
    push(reply('r1', 'Where should I start?'));
    expect(announcer()).toBe(region);
    expect(region).toHaveTextContent('Where should I start?');
  });

  it('does not announce history that loads later, and forgets the reply in another session', async () => {
    let finish: (h: ChatMessage[]) => void = () => undefined;
    h.api.chat.history.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const view = renderPanel();
    await screen.findByText('Retest which finding?');
    await act(async () => finish([reply('late', 'Only in the run history')]));
    expect(await screen.findByText('Only in the run history')).toBeInTheDocument();
    expect(announcer()).toBeEmptyDOMElement();
    push(reply('r1', 'Found an open port.'));
    expect(announcer()).toHaveTextContent('Found an open port.');
    h.ui.activeSessionId = 'ses-2';
    view.rerender(panel());
    await waitFor(() => expect(announcer()).toBeEmptyDOMElement());
  });
});

describe('copy without a clipboard', () => {
  it('says so when the message could not be copied', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    useToasts.setState({ toasts: [] });
    renderPanel();
    fireEvent.click((await screen.findAllByRole('button', { name: 'Copy message' }))[0]!);
    await waitFor(() => expect(useToasts.getState().toasts[0]?.title).toBe('Could not copy to clipboard'));
  });
});

describe('typing with messages on screen', () => {
  it('does not render the markdown of the messages again', async () => {
    Object.assign(h.api.files, { thumbUrl: () => '/thumb', url: () => '/file' });
    h.sessionHistory.mockResolvedValueOnce([
      ...h.thread,
      {
        id: 'm5', runId: 'run-2', role: 'assistant', text: 'Here it is ![shot](attachment:f1)',
        ts: '2026-12-02T10:02:00Z',
        attachments: [{ fileId: 'f1', filename: 'shot.png', contentType: 'image/png', size: 3 }],
      },
    ]);
    const box = await composer();
    await screen.findByText('Which scope first?');
    await screen.findByText(/Here it is/);
    await act(() => new Promise((resolve) => setTimeout(resolve, 100)));
    const before = markdownRenders.count;
    expect(before).toBeGreaterThan(0);

    type(box, 'a');
    type(box, 'ab');
    type(box, 'abc');

    expect(box).toHaveValue('abc');
    expect(markdownRenders.count).toBe(before);
  });
});

describe('Escape in the Add context menu', () => {
  const openFindings = async () => {
    renderPanel();
    const button = await screen.findByRole('button', { name: 'Add context' });
    fireEvent.click(button);
    fireEvent.click(screen.getByRole('button', { name: /Reference a finding/ }));
    expect(screen.getByPlaceholderText('Search...')).toHaveFocus();
    return button;
  };
  const pressEscape = () => {
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByRole('button', { name: 'Close menu' })).not.toBeInTheDocument();
  };

  it('returns the focus from the search field to the button', async () => {
    const button = await openFindings();
    pressEscape();
    expect(button).toHaveFocus();
  });

  it('returns the focus to the button when nothing has it', async () => {
    const button = await openFindings();
    screen.getByPlaceholderText('Search...').blur();
    expect(document.body).toHaveFocus();
    pressEscape();
    expect(button).toHaveFocus();
  });

  it('leaves the focus in the message box', async () => {
    await openFindings();
    const box = screen.getByRole('textbox', { name: 'Message' });
    box.focus();
    pressEscape();
    expect(box).toHaveFocus();
  });
});
