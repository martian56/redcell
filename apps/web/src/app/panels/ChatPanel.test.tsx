import { beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ChatMessage, EventMsg, Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeRunId: 'run-2' as string | null, activeSessionId: 'ses-1' };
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
      id: 'm3', runId: 'run-2', role: 'assistant', text: 'Retest which finding?', options: ['F-1', 'F-2'],
      ts: '2026-12-02T10:01:00Z',
    },
  ];
  const sessionHistory = vi.fn(async () => thread);
  const runHistory = vi.fn(async (runId: string) => thread.filter((m) => m.runId === runId));
  const api = {
    chat: {
      sessionHistory,
      history: runHistory,
      subscribe: vi.fn(() => () => undefined),
      send: vi.fn(),
    },
    runs: {
      list: vi.fn(async () => runs),
      get: vi.fn(async (id: string) => runs.find((r) => r.id === id)),
    },
    events: { subscribe: vi.fn(() => () => undefined), history: vi.fn(async () => []) },
    findings: { list: vi.fn(async () => []) },
    loot: { list: vi.fn(async () => []) },
    files: { downloadUrl: (id: string) => `/files/${id}`, upload: vi.fn() },
  };
  return { ui, runs, thread, api, sessionHistory };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { ChatPanel, isImageType, liveStatus, runDividerLabel, startsRun } from './ChatPanel';

beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
});

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ChatPanel />
    </QueryClientProvider>,
  );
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

  it('keeps answer options of an older run inert and the selected run clickable', async () => {
    renderPanel();
    const option = (label: string) => screen.getByText(label).closest('button');
    await screen.findByText('Web only');
    expect(option('Web only')).toBeDisabled();
    expect(option('Everything')).toBeDisabled();
    expect(option('F-1')).toBeEnabled();
    expect(screen.getAllByText('Needs your answer')).toHaveLength(1);
  });

  it('shows the empty state only when the session has no messages', async () => {
    h.sessionHistory.mockResolvedValueOnce([]);
    const runHistory = h.api.chat.history;
    runHistory.mockResolvedValueOnce([]);
    renderPanel();
    expect(await screen.findByText('The run is live. Where should it go?')).toBeInTheDocument();
    expect(screen.queryByText(/^Full assessment, /)).not.toBeInTheDocument();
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

  it('starts a run at the top and wherever the run changes', () => {
    expect(msgs.map((_, i) => startsRun(msgs, i))).toEqual([true, false, true]);
  });

  it('names the run and its date, with a fallback for unknown runs', () => {
    expect(runDividerLabel(h.runs[1], msgs[0]!.ts)).toMatch(/^Full assessment, .+/);
    expect(runDividerLabel(undefined, msgs[0]!.ts)).toMatch(/^Earlier run, .+/);
  });
});
