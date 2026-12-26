import { useLayoutEffect } from 'react';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useNavigate, type NavigateFunction } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useUI } from '@/store/ui';
import { usedPanels, useWorkspace } from '@/store/workspace';

type FakeSession = { id: string; kind: string; status: string };

const h = vi.hoisted(() => ({ sessions: {} as Record<string, unknown>, fetching: false, failed: false, error: null as unknown }));

vi.mock('@/features/hooks', () => ({
  useSession: (id: string | null) => ({ data: id ? h.sessions[id] : undefined, isLoading: false, isFetching: h.fetching, isRefetchError: h.failed, error: h.error }),
}));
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
function Nav() {
  go = useNavigate();
  return null;
}

function tree() {
  return (
    <MemoryRouter initialEntries={['/sessions/a']}>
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

it('says so when the session does not exist', () => {
  h.sessions = {};
  h.error = Object.assign(new Error('404'), { status: 404 });
  render(tree());
  expect(screen.getByText('This session was not found. It may have been deleted.')).toBeInTheDocument();
  expect(screen.queryByTestId('panels')).toBeNull();
  act(() => screen.getByRole('link', { name: 'Go to sessions' }).click());
  expect(screen.getByText('list')).toBeInTheDocument();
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

  it('uses the layout of the new kind when the session kind is changed', () => {
    const view = render(tree());
    put({ id: 'a', kind: 'osint', status: 'active' });
    view.rerender(tree());
    expect(useWorkspace.getState().kind).toBe('osint');
    expect(shown()).toContain('intel');
  });
});
