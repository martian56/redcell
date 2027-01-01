import { useLayoutEffect } from 'react';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation, useNavigate, type NavigateFunction } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useUI } from '@/store/ui';
import { usedPanels, useWorkspace } from '@/store/workspace';

type FakeSession = { id: string; kind: string; status: string };

const h = vi.hoisted(() => ({ sessions: {} as Record<string, unknown>, fetching: false, failed: false, error: null as unknown, reap: vi.fn() }));

vi.mock('@/features/hooks', () => ({
  useSession: (id: string | null) => ({ data: id ? h.sessions[id] : undefined, isLoading: false, isFetching: h.fetching, isRefetchError: h.failed, error: h.error }),
}));
vi.mock('@/lib/terminals', () => ({ reapTerminals: h.reap }));
vi.mock('@/features/panelHints', () => ({ usePanelHints: () => undefined }));
vi.mock('@/features/autoReadAloud', () => ({ useAutoReadAloud: () => undefined }));
vi.mock('./useConsoleRun', () => ({ RUN_PARAM: 'run', useConsoleRun: () => undefined }));

const frames: { store: string | null; ui: string | null; panels: string[] }[] = [];

vi.mock('./Workspace', () => ({
  Workspace: () => {
    const tiles = useWorkspace((s) => s.tiles);
    const store = useWorkspace((s) => s.sessionId);
    const ui = useUI((s) => s.activeSessionId);
    useLayoutEffect(() => {
      frames.push({ store, ui, panels: [...usedPanels(tiles)] });
    });
    return <div data-testid="panels">{[...usedPanels(tiles)].join(' ')}</div>;
  },
}));

import { ConsolePage } from './ConsolePage';

let go: NavigateFunction;
let search = '';
function Nav() {
  go = useNavigate();
  search = useLocation().search;
  return null;
}

function tree(at = '/sessions/a') {
  return (
    <MemoryRouter initialEntries={[at]}>
      <Nav />
      <Routes>
        <Route path="/sessions/:id" element={<ConsolePage />} />
        <Route path="/sessions" element={<div>list</div>} />
      </Routes>
    </MemoryRouter>
  );
}

const shown = () => screen.getByTestId('panels').textContent;

function put(...sessions: FakeSession[]) {
  for (const s of sessions) h.sessions[s.id] = s;
}

beforeEach(() => {
  h.sessions = {};
  h.fetching = false;
  h.failed = false;
  h.error = null;
  frames.length = 0;
  useWorkspace.setState({ sessionId: null, saved: {}, carried: null, popped: {}, maximized: null });
  useUI.setState({ activeSessionId: null });
  put({ id: 'a', kind: 'network', status: 'active' }, { id: 'b', kind: 'code', status: 'active' });
});

function tileOf(panel: string): string {
  const { tiles } = useWorkspace.getState();
  return Object.keys(tiles).find((t) => tiles[t]!.panels.includes(panel as never))!;
}

function maximizedPanels(): string[] {
  const { maximized, tiles } = useWorkspace.getState();
  return maximized ? tiles[maximized]!.panels : [];
}

describe('the maximized panel in the address', () => {
  it('is written when a panel is maximized and removed when the layout is restored', () => {
    render(tree('/sessions/a?run=r1'));
    act(() => useWorkspace.getState().toggleMaximize(tileOf('chat')));
    expect(search).toBe('?run=r1&max=chat');
    act(() => useWorkspace.getState().restore());
    expect(search).toBe('?run=r1');
  });

  it('is maximized again after a refresh', () => {
    const view = render(tree());
    act(() => useWorkspace.getState().revealPanel('findings'));
    act(() => useWorkspace.getState().toggleMaximize(tileOf('findings')));
    const address = `/sessions/a${search}`;
    view.unmount();
    expect(useWorkspace.getState().maximized).toBeNull();
    render(tree(address));
    expect(maximizedPanels()).toEqual(['findings']);
    expect(search).toBe('?max=findings');
    act(() => useWorkspace.getState().restore());
    expect(search).toBe('');
  });

  it('opens a panel from a shared address that this layout does not have', () => {
    render(tree('/sessions/a?max=loot'));
    expect(maximizedPanels()).toEqual(['loot']);
    expect(shown()).toBe('chat loot');
  });

  it('names the tab in front of the maximized group', () => {
    render(tree());
    const id = tileOf('chat');
    act(() => useWorkspace.getState().addTab(id, 'files'));
    act(() => useWorkspace.getState().toggleMaximize(id));
    expect(search).toBe('?max=files');
    act(() => useWorkspace.getState().setActive(id, 'chat'));
    expect(search).toBe('?max=chat');
  });

  it('drops a panel that does not exist or does not fit the session', () => {
    const view = render(tree('/sessions/a?max=nothing'));
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(search).toBe('');
    view.unmount();
    render(tree('/sessions/a?max=device'));
    expect(shown()).toBe('chat');
    expect(search).toBe('');
  });

  it('follows the address and does not carry over to another session', () => {
    render(tree('/sessions/a?max=chat'));
    act(() => go('/sessions/b'));
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(search).toBe('');
    act(() => go(-1));
    expect(maximizedPanels()).toEqual(['chat']);
    expect(search).toBe('?max=chat');
  });

  it('stays restored when a run starting brings up Activity', () => {
    put({ id: 'a', kind: 'network', status: 'planning' });
    const view = render(tree('/sessions/a?max=chat'));
    expect(maximizedPanels()).toEqual(['chat']);
    put({ id: 'a', kind: 'network', status: 'active' });
    view.rerender(tree());
    expect(shown()).toBe('chat feed');
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(search).toBe('');
  });
});

describe('ConsolePage layouts', () => {
  it('opens a session with no saved layout on the chat and keeps its kind', () => {
    render(tree());
    expect(shown()).toBe('chat');
    expect(useWorkspace.getState().kind).toBe('network');
  });

  it('switches sessions without mixing their layouts', () => {
    render(tree());
    act(() => useWorkspace.getState().revealPanel('findings'));
    expect(shown()).toBe('chat findings');
    frames.length = 0;
    act(() => go('/sessions/b'));
    expect(shown()).toBe('chat');
    const inB = frames.filter((f) => f.store === 'b');
    expect(inB.length).toBeGreaterThan(0);
    for (const frame of inB) expect(frame).toEqual({ store: 'b', ui: 'b', panels: ['chat'] });
    act(() => useWorkspace.getState().revealPanel('files'));
    act(() => go('/sessions/a'));
    expect(shown()).toBe('chat findings');
    act(() => go('/sessions/b'));
    expect(shown()).toBe('chat files');
  });

  it('lets go of the session when the page closes', () => {
    render(tree());
    act(() => go('/sessions'));
    expect(useWorkspace.getState().sessionId).toBeNull();
    act(() => go('/sessions/a'));
    expect(shown()).toBe('chat');
  });

  it('adds Activity when planning turns into a run', () => {
    put({ id: 'a', kind: 'network', status: 'planning' });
    const view = render(tree());
    expect(useWorkspace.getState().kind).toBe('planning');
    put({ id: 'a', kind: 'network', status: 'active' });
    view.rerender(tree());
    expect(shown()).toBe('chat feed');
    expect(useWorkspace.getState().kind).toBe('network');
  });

  it('keeps a saved layout while an outdated planning status is refreshed', () => {
    useWorkspace.getState().openSession('a');
    useWorkspace.getState().adoptKind('network');
    useWorkspace.getState().revealPanel('findings');
    useWorkspace.getState().openSession(null);
    put({ id: 'a', kind: 'network', status: 'planning' });
    h.fetching = true;
    const view = render(tree());
    put({ id: 'a', kind: 'network', status: 'active' });
    h.fetching = false;
    view.rerender(tree());
    expect(shown()).toBe('chat findings');
  });

  it('keeps a saved layout when refreshing an outdated planning status fails', () => {
    useWorkspace.getState().openSession('a');
    useWorkspace.getState().adoptKind('network');
    useWorkspace.getState().revealPanel('findings');
    useWorkspace.getState().openSession(null);
    put({ id: 'a', kind: 'network', status: 'planning' });
    h.fetching = true;
    const view = render(tree());
    h.fetching = false;
    h.failed = true;
    view.rerender(tree());
    expect(shown()).toBe('chat findings');
    expect(useWorkspace.getState().kind).toBe('network');
  });

  function saveOsintLayout() {
    useWorkspace.getState().openSession('a');
    useWorkspace.getState().adoptKind('osint');
    useWorkspace.getState().revealPanel('intel');
    useWorkspace.getState().openSession(null);
  }

  it('keeps a saved layout while an outdated kind is refreshed', () => {
    saveOsintLayout();
    h.fetching = true;
    const view = render(tree());
    expect(shown()).toBe('chat intel');
    put({ id: 'a', kind: 'osint', status: 'active' });
    h.fetching = false;
    view.rerender(tree());
    expect(shown()).toBe('chat intel');
    expect(useWorkspace.getState().saved.a!.kind).toBe('osint');
  });

  it('keeps a saved layout when refreshing an outdated kind fails', () => {
    saveOsintLayout();
    h.failed = true;
    render(tree());
    expect(shown()).toBe('chat intel');
    expect(useWorkspace.getState().kind).toBe('osint');
  });

  it('applies a changed kind once the refresh has succeeded', () => {
    saveOsintLayout();
    h.fetching = true;
    const view = render(tree());
    h.fetching = false;
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('network');
    expect(shown()).toContain('proxy');
  });

  it('keeps the planning layout until the refresh has shown the real kind', () => {
    put({ id: 'a', kind: 'network', status: 'planning' });
    const view = render(tree());
    expect(useWorkspace.getState().kind).toBe('planning');
    put({ id: 'a', kind: 'network', status: 'active' });
    h.fetching = true;
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('planning');
    expect(shown()).toBe('chat');
    put({ id: 'a', kind: 'osint', status: 'active' });
    h.fetching = false;
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('osint');
    expect(shown()).toBe('chat feed');
  });

  it('keeps the planning layout when refreshing a run that began fails', () => {
    put({ id: 'a', kind: 'network', status: 'planning' });
    const view = render(tree());
    put({ id: 'a', kind: 'network', status: 'active' });
    h.fetching = true;
    view.rerender(tree());
    h.fetching = false;
    h.failed = true;
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('planning');
    expect(shown()).toBe('chat');
    h.failed = false;
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('network');
    expect(shown()).toBe('chat feed');
  });

  it('uses the layout of the new kind when the session kind is changed', () => {
    const view = render(tree());
    put({ id: 'a', kind: 'osint', status: 'active' });
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('osint');
    expect(shown()).toContain('intel');
  });
});

it('closes the terminals only when you leave the session', () => {
  render(tree('/sessions/a'));
  h.reap.mockClear();
  act(() => useWorkspace.getState().toggleMaximize(tileOf('chat')));
  expect(h.reap).not.toHaveBeenCalled();
  act(() => go('/sessions'));
  expect(h.reap).toHaveBeenCalledWith([]);
});

it('says so when the session does not exist', () => {
  h.sessions = {};
  h.error = Object.assign(new Error('404'), { status: 404 });
  render(tree());
  expect(screen.getByText('This session was not found. It may have been deleted.')).toBeInTheDocument();
  expect(screen.queryByTestId('panels')).toBeNull();
  act(() => screen.getByRole('link', { name: 'Go to sessions' }).click());
  expect(screen.getByText('list')).toBeInTheDocument();
});
