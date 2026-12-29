import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render } from '@testing-library/react';
import type { EventMsg } from '@redcell/api-client';
import { useUI } from '@/store/ui';
import { arrangeTiles } from '@/test/arrangeTiles';
import { useWorkspace, type PanelId } from '@/store/workspace';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => {
  const listeners = new Map<string, ((e: EventMsg) => void)[]>();
  const api = {
    events: {
      history: vi.fn(async () => [] as EventMsg[]),
      subscribe: vi.fn((runId: string, cb: (e: EventMsg) => void) => {
        listeners.set(runId, [...(listeners.get(runId) ?? []), cb]);
        return () => listeners.set(runId, (listeners.get(runId) ?? []).filter((x) => x !== cb));
      }),
    },
  };
  return { listeners, api };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { parsePanelHint, placePanel, resetPanelHints, usePanelHints } from './panelHints';

let seq = 0;
function hint(panel: string, runId = 'run-1', reason = 'the agent opened the browser'): EventMsg {
  seq += 1;
  return {
    id: `ev-${seq}`,
    ts: '2026-12-19T10:00:00Z',
    runId,
    source: 'orchestrator',
    type: 'panel_hint',
    text: JSON.stringify({ panel, reason }),
  };
}

function emit(e: EventMsg, runId = 'run-1') {
  act(() => (h.listeners.get(runId) ?? []).forEach((cb) => cb(e)));
}

function Probe({ runId, kind }: { runId: string | null; kind?: string }) {
  usePanelHints(runId, kind);
  return null;
}

function tileOf(panel: PanelId) {
  return Object.entries(useWorkspace.getState().tiles).find(([, t]) => t.panels.includes(panel));
}

function toasts() {
  return useToasts.getState().toasts.map((t) => t.title);
}

beforeEach(() => {
  resetPanelHints();
  h.listeners.clear();
  h.api.events.history.mockClear();
  useWorkspace.setState({ popped: {} });
  useWorkspace.getState().applyKind('network');
  useWorkspace.getState().reset();
  arrangeTiles();
  useUI.setState({ activeRunId: 'run-1', autoOpenPanels: true });
  useToasts.setState({ toasts: [] });
});

afterEach(() => {
  resetPanelHints();
});

describe('parsePanelHint', () => {
  it('reads the panel and reason', () => {
    expect(parsePanelHint('{"panel":"browser","reason":"the agent opened the browser"}')).toEqual({
      panel: 'browser',
      reason: 'the agent opened the browser',
    });
  });

  it('rejects bad JSON, wrong shapes and unknown panels', () => {
    expect(parsePanelHint('not json')).toBeNull();
    expect(parsePanelHint('{"panel":')).toBeNull();
    expect(parsePanelHint('[]')).toBeNull();
    expect(parsePanelHint('"browser"')).toBeNull();
    expect(parsePanelHint('{"panel":"spaceship"}')).toBeNull();
    expect(parsePanelHint('{"reason":"x"}')).toBeNull();
  });

  it('tolerates a missing reason', () => {
    expect(parsePanelHint('{"panel":"plan"}')).toEqual({ panel: 'plan', reason: '' });
  });
});

describe('placePanel', () => {
  it('adds the browser as a tab next to the terminals when it is not open', () => {
    const [termTile] = tileOf('terminals')!;
    useWorkspace.getState().closeTab(termTile, 'browser');
    expect(placePanel(useWorkspace.getState().tiles, 'browser')).toEqual({ action: 'tab', tileId: termTile });
  });

  it('falls back to a new tile when no related panel is open', () => {
    expect(placePanel({ a: { panels: ['chat'], active: 'chat' } }, 'plan')).toEqual({ action: 'tile' });
  });

  it('never hides the chat to show a panel', () => {
    expect(placePanel({ a: { panels: ['chat', 'browser'], active: 'chat' } }, 'browser')).toEqual({ action: 'skip' });
    expect(placePanel({ a: { panels: ['chat', 'context'], active: 'chat' } }, 'plan')).toEqual({ action: 'tile' });
  });

  it('tabs onto an existing non-feed tile instead of adding a fourth tile', () => {
    expect(
      placePanel(
        {
          a: { panels: ['chat'], active: 'chat' },
          b: { panels: ['feed'], active: 'feed' },
          c: { panels: ['plan'], active: 'plan' },
        },
        'terminals',
      ),
    ).toEqual({ action: 'tab', tileId: 'c' });
  });

  it('protects the displayed panel when the stored active panel is popped out', () => {
    const popped = { agents: { sessionId: 'ses-1' } };
    expect(
      placePanel(
        {
          a: { panels: ['chat', 'agents'], active: 'agents' },
          b: { panels: ['feed'], active: 'feed' },
          c: { panels: ['plan'], active: 'plan' },
        },
        'reports',
        popped,
        'ses-1',
      ),
    ).toEqual({ action: 'tab', tileId: 'c' });
  });
});

describe('usePanelHints', () => {
  it('only activates a panel that is already a tab', () => {
    render(<Probe runId="run-1" kind="network" />);
    const before = useWorkspace.getState().layout;
    const count = Object.keys(useWorkspace.getState().tiles).length;
    const [tileId, tile] = tileOf('browser')!;
    expect(tile.active).toBe('terminals');
    emit(hint('browser'));
    const after = useWorkspace.getState();
    expect(after.tiles[tileId]).toEqual({ panels: tile.panels, active: 'browser' });
    expect(after.layout).toBe(before);
    expect(Object.keys(after.tiles)).toHaveLength(count);
    expect(toasts()).toEqual(['Browser panel opened: the agent opened the browser']);
  });

  it('does nothing when the panel is already visible', () => {
    render(<Probe runId="run-1" kind="network" />);
    const before = useWorkspace.getState().tiles;
    emit(hint('findings', 'run-1', 'the agent logged a finding'));
    expect(useWorkspace.getState().tiles).toBe(before);
    expect(toasts()).toEqual([]);
  });

  it('restores the workspace when the panel to activate sits in a hidden group', () => {
    render(<Probe runId="run-1" kind="network" />);
    useWorkspace.getState().toggleMaximize(tileOf('chat')![0]);
    const [tileId] = tileOf('browser')!;
    emit(hint('browser'));
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(useWorkspace.getState().tiles[tileId]!.active).toBe('browser');
  });

  it('restores the workspace when an already active panel sits in a hidden group', () => {
    render(<Probe runId="run-1" kind="network" />);
    useWorkspace.getState().toggleMaximize(tileOf('chat')![0]);
    emit(hint('findings', 'run-1', 'the agent logged a finding'));
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(toasts()).toEqual(['Findings panel opened: the agent logged a finding']);
  });

  it('keeps the maximize when the hinted panel is in the maximized group', () => {
    render(<Probe runId="run-1" kind="network" />);
    const [tileId] = tileOf('findings')!;
    useWorkspace.getState().toggleMaximize(tileId);
    emit(hint('findings'));
    expect(useWorkspace.getState().maximized).toBe(tileId);
    expect(toasts()).toEqual([]);
  });

  it('restores the workspace when a hint adds a tab to a hidden group', () => {
    render(<Probe runId="run-1" kind="network" />);
    useWorkspace.getState().toggleMaximize(tileOf('chat')![0]);
    const [ctxTile] = tileOf('context')!;
    emit(hint('plan', 'run-1', 'the agent wrote a plan'));
    expect(useWorkspace.getState().tiles[ctxTile]!.active).toBe('plan');
    expect(useWorkspace.getState().maximized).toBeNull();
  });

  it('adds the plan as a tab beside the context panel', () => {
    render(<Probe runId="run-1" kind="network" />);
    const [ctxTile] = tileOf('context')!;
    emit(hint('plan', 'run-1', 'the agent wrote a plan'));
    expect(useWorkspace.getState().tiles[ctxTile]!.active).toBe('plan');
    expect(toasts()).toEqual(['Plan panel opened: the agent wrote a plan']);
  });

  it('ignores history and never fetches it', async () => {
    h.api.events.history.mockResolvedValue([hint('plan')]);
    render(<Probe runId="run-1" kind="network" />);
    await act(async () => {});
    expect(h.api.events.history).not.toHaveBeenCalled();
    expect(tileOf('plan')).toBeUndefined();
  });

  it('ignores hints for another run', () => {
    render(<Probe runId="run-1" kind="network" />);
    emit(hint('plan', 'run-2'));
    expect(tileOf('plan')).toBeUndefined();
  });

  it('ignores hints once the operator has switched to another run', () => {
    render(<Probe runId="run-1" kind="network" />);
    useUI.setState({ activeRunId: 'run-2' });
    emit(hint('plan'));
    expect(tileOf('plan')).toBeUndefined();
  });

  it('ignores hints when the setting is off', () => {
    useUI.setState({ autoOpenPanels: false });
    render(<Probe runId="run-1" kind="network" />);
    emit(hint('plan'));
    expect(tileOf('plan')).toBeUndefined();
    expect(toasts()).toEqual([]);
  });

  it('ignores panels the session kind does not allow', () => {
    useWorkspace.getState().applyKind('code');
    render(<Probe runId="run-1" kind="code" />);
    emit(hint('browser'));
    expect(tileOf('browser')).toBeUndefined();
    emit(hint('device'));
    expect(tileOf('device')).toBeUndefined();
  });

  it('ignores bad hint payloads', () => {
    render(<Probe runId="run-1" kind="network" />);
    emit({ ...hint('plan'), text: '{oops' });
    expect(tileOf('plan')).toBeUndefined();
  });

  it('acts at most once per panel per run', () => {
    render(<Probe runId="run-1" kind="network" />);
    const [tileId] = tileOf('browser')!;
    emit(hint('browser'));
    useWorkspace.getState().setActive(tileId, 'terminals');
    emit(hint('browser'));
    expect(useWorkspace.getState().tiles[tileId]!.active).toBe('terminals');
    expect(toasts()).toHaveLength(1);
  });

  it('does not reopen the plan after the operator closed it', () => {
    render(<Probe runId="run-1" kind="network" />);
    const [ctxTile] = tileOf('context')!;
    useWorkspace.getState().addTab(ctxTile, 'plan');
    useWorkspace.getState().closeTab(ctxTile, 'plan');
    emit(hint('plan'));
    expect(tileOf('plan')).toBeUndefined();
  });

  it('opens the plan in another session after it was closed in this one', () => {
    useWorkspace.getState().openSession('ses-1');
    useWorkspace.getState().freshLayout('network');
    render(<Probe runId="run-1" kind="network" />);
    const [tile] = tileOf('context')!;
    useWorkspace.getState().addTab(tile, 'plan');
    useWorkspace.getState().closeTab(tile, 'plan');
    useWorkspace.getState().openSession('ses-2');
    useWorkspace.getState().adoptKind('network');
    emit(hint('plan'));
    expect(tileOf('plan')).toBeDefined();
    useWorkspace.getState().openSession(null);
  });

  it('leaves a popped out panel in its window and says nothing', () => {
    render(<Probe runId="run-1" kind="network" />);
    const before = useWorkspace.getState().tiles;
    useWorkspace.getState().popOut('ses-1', 'browser');
    emit(hint('browser'));
    expect(useWorkspace.getState().tiles).toBe(before);
    expect(toasts()).toEqual([]);
  });

  it('does not count popping out as closing', () => {
    render(<Probe runId="run-1" kind="network" />);
    const [ctxTile] = tileOf('context')!;
    useWorkspace.getState().addTab(ctxTile, 'plan');
    useWorkspace.getState().popOut('ses-1', 'plan');
    useWorkspace.getState().dock('plan');
    useWorkspace.getState().setActive(ctxTile, 'context');
    emit(hint('plan'));
    expect(useWorkspace.getState().tiles[ctxTile]!.active).toBe('plan');
  });

  it('keeps focus in the composer', async () => {
    vi.useFakeTimers();
    try {
      const input = document.createElement('textarea');
      document.body.appendChild(input);
      input.focus();
      render(<Probe runId="run-1" kind="network" />);
      emit(hint('plan'));
      document.body.focus();
      (document.activeElement as HTMLElement | null)?.blur();
      await act(async () => {
        vi.runAllTimers();
      });
      expect(document.activeElement).toBe(input);
      input.remove();
    } finally {
      vi.useRealTimers();
    }
  });
});
