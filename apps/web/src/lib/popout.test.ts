import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { arrangeTiles } from '@/test/arrangeTiles';
import { useWorkspace, usedPanels } from '@/store/workspace';
import { useToasts } from '@/components/ui/toast';
import { useUI } from '@/store/ui';
import { createElement, type ReactNode } from 'react';
import { renderHook } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import {
  BEAT_MS,
  CHECK_MS,
  GRACE_MS,
  forgetPanelWindows,
  openPanelWindow,
  panelWindowName,
  panelWindowPath,
  parsePopoutMessage,
  popoutChannelName,
  startPanelAnnouncer,
  startPopoutHost,
  openerShowsConsole,
  useConsoleNavigate,
} from './popout';

class FakeChannel {
  static all: FakeChannel[] = [];
  static sent: { name: string; data: unknown }[] = [];
  onmessage: ((e: MessageEvent) => void) | null = null;
  closed = false;
  constructor(public name: string) {
    FakeChannel.all.push(this);
  }
  postMessage(data: unknown) {
    FakeChannel.sent.push({ name: this.name, data });
    for (const c of FakeChannel.all) {
      if (c !== this && !c.closed && c.name === this.name) c.onmessage?.({ data } as MessageEvent);
    }
  }
  close() {
    this.closed = true;
  }
}

const SID = 'ses-1';
const deps = { Channel: FakeChannel };

function shown(panel: string): boolean {
  return usedPanels(useWorkspace.getState().tiles).has(panel as never) && !useWorkspace.getState().popped[panel as never];
}

type FakeWindow = Window & { closed: boolean; location: { pathname: string; replace: ReturnType<typeof vi.fn> } };

function fakeWindow(pathname = 'blank'): FakeWindow {
  return { closed: false, focus: vi.fn(), location: { pathname, replace: vi.fn() } } as unknown as FakeWindow;
}

beforeEach(() => {
  vi.useFakeTimers();
  FakeChannel.all = [];
  FakeChannel.sent = [];
  forgetPanelWindows();
  useWorkspace.setState({ popped: {} });
  useWorkspace.getState().applyKind('network');
  useWorkspace.getState().reset();
  arrangeTiles();
  useToasts.setState({ toasts: [] });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('popout naming', () => {
  it('uses a stable path, window name and channel per session and panel', () => {
    expect(panelWindowPath(SID, 'terminals')).toBe('/sessions/ses-1/panel/terminals');
    expect(panelWindowName(SID, 'terminals')).toBe('redcell-panel-ses-1-terminals');
    expect(panelWindowName('a b', 'chat')).toBe('redcell-panel-a_b-chat');
    expect(popoutChannelName(SID)).toBe('redcell.popout.ses-1');
  });

  it('parses only known messages', () => {
    expect(parsePopoutMessage({ type: 'beat', panel: 'chat' })).toEqual({ type: 'beat', panel: 'chat' });
    expect(parsePopoutMessage({ type: 'ping' })).toEqual({ type: 'ping' });
    expect(parsePopoutMessage({ type: 'beat', panel: 'nope' })).toBeNull();
    expect(parsePopoutMessage({ type: 'other', panel: 'chat' })).toBeNull();
    expect(parsePopoutMessage('beat')).toBeNull();
  });
});

describe('openPanelWindow', () => {
  it('opens a named popup and pops the panel out', () => {
    const w = fakeWindow();
    const open = vi.spyOn(window, 'open').mockReturnValue(w);
    expect(openPanelWindow(SID, 'terminals', 'run-1')).toBe(true);
    expect(open).toHaveBeenCalledWith(
      '',
      'redcell-panel-ses-1-terminals',
      expect.stringMatching(/^popup,width=\d+,height=\d+,left=\d+,top=\d+$/),
    );
    expect(w.location.replace).toHaveBeenCalledWith('/sessions/ses-1/panel/terminals?run=run-1');
    expect(shown('terminals')).toBe(false);
    expect(useWorkspace.getState().popped.terminals?.sessionId).toBe(SID);
  });

  it('focuses the open window instead of opening a second one', () => {
    const w = fakeWindow();
    const open = vi.spyOn(window, 'open').mockReturnValue(w);
    openPanelWindow(SID, 'terminals');
    openPanelWindow(SID, 'terminals');
    expect(open).toHaveBeenCalledTimes(1);
    expect(w.focus).toHaveBeenCalledTimes(2);
  });

  it('reuses a live panel window without reloading it after the console lost its handle', () => {
    const w = fakeWindow('/sessions/ses-1/panel/terminals');
    vi.spyOn(window, 'open').mockReturnValue(w);
    const panelSide = new FakeChannel(popoutChannelName(SID));
    const asked: unknown[] = [];
    panelSide.onmessage = (e) => asked.push(e.data);
    openPanelWindow(SID, 'terminals', 'run-1', deps);
    expect(w.location.replace).not.toHaveBeenCalled();
    expect(w.focus).toHaveBeenCalled();
    expect(asked).toEqual([{ type: 'focus', panel: 'terminals' }]);
  });

  it('hands the asked question to a popped out Chat window', () => {
    const focus = vi.spyOn(window, 'focus').mockImplementation(() => undefined);
    const w = fakeWindow('/sessions/ses-1/panel/chat');
    vi.spyOn(window, 'open').mockReturnValue(w);
    const chat = startPanelAnnouncer(SID, 'chat', deps);
    useUI.setState({ questionFocus: null });
    openPanelWindow(SID, 'chat', 'run-1', deps, 'msg-q');
    expect(focus).toHaveBeenCalled();
    expect(useUI.getState().questionFocus).toMatchObject({ messageId: 'msg-q' });
    expect(parsePopoutMessage({ type: 'focus', panel: 'chat', messageId: 'msg-q' })).toEqual({
      type: 'focus',
      panel: 'chat',
      messageId: 'msg-q',
    });
    chat.stop();
    useUI.setState({ questionFocus: null });
  });

  it('hands the approval and its run to a popped out Chat window', () => {
    vi.spyOn(window, 'focus').mockImplementation(() => undefined);
    const w = fakeWindow('/sessions/ses-1/panel/chat');
    vi.spyOn(window, 'open').mockReturnValue(w);
    const showRun = vi.fn();
    const chat = startPanelAnnouncer(SID, 'chat', deps, showRun);
    useUI.setState({ approvalFocus: null });
    openPanelWindow(SID, 'chat', 'run-1', deps, null, 'ie-1');
    openPanelWindow(SID, 'chat', 'run-2', deps, null, 'ie-2');
    expect(showRun.mock.calls).toEqual([['run-1'], ['run-2']]);
    expect(useUI.getState().approvalFocus).toMatchObject({ eventId: 'ie-2' });
    chat.stop();
    useUI.setState({ approvalFocus: null });
  });

  it('opens a new Chat window at the asked question', () => {
    const w = fakeWindow();
    vi.spyOn(window, 'open').mockReturnValue(w);
    openPanelWindow(SID, 'chat', 'run-1', deps, 'msg-q');
    expect(w.location.replace).toHaveBeenCalledWith('/sessions/ses-1/panel/chat?run=run-1&ask=msg-q');
  });

  it('loads the panel when the named window shows something else', () => {
    const w = fakeWindow('/sessions/ses-1/panel/chat');
    vi.spyOn(window, 'open').mockReturnValue(w);
    openPanelWindow(SID, 'terminals', null, deps);
    expect(w.location.replace).toHaveBeenCalledWith('/sessions/ses-1/panel/terminals');
  });

  it('a panel window focuses itself when asked and the console does not dock it', () => {
    const focus = vi.spyOn(window, 'focus').mockImplementation(() => undefined);
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'terminals', deps);
    const b = startPanelAnnouncer(SID, 'chat', deps);
    new FakeChannel(popoutChannelName(SID)).postMessage({ type: 'focus', panel: 'terminals' });
    expect(focus).toHaveBeenCalledTimes(1);
    expect(shown('terminals')).toBe(false);
    a.stop();
    b.stop();
    stop();
  });

  it('leaves the layout alone and says so when the popup is blocked', () => {
    vi.spyOn(window, 'open').mockReturnValue(null);
    const before = useWorkspace.getState().tiles;
    expect(openPanelWindow(SID, 'terminals')).toBe(false);
    expect(useWorkspace.getState().tiles).toBe(before);
    expect(useWorkspace.getState().popped).toEqual({});
    expect(useToasts.getState().toasts[0]?.title).toBe(
      'The browser blocked the new window. Allow pop-ups for this site and try again.',
    );
  });
});

describe('popout host and announcer', () => {
  it('adopts a panel window that announces itself', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'chat', deps);
    expect(shown('chat')).toBe(false);
    expect(useWorkspace.getState().popped.chat?.sessionId).toBe(SID);
    a.stop();
    stop();
  });

  it('ignores windows of other sessions', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer('ses-2', 'chat', deps);
    expect(shown('chat')).toBe(true);
    a.stop();
    stop();
  });

  it('beats on an interval and answers pings', () => {
    const a = startPanelAnnouncer(SID, 'chat', deps);
    const probe = new FakeChannel(popoutChannelName(SID));
    const got: unknown[] = [];
    probe.onmessage = (e) => got.push(e.data);
    vi.advanceTimersByTime(BEAT_MS);
    expect(got).toEqual([{ type: 'beat', panel: 'chat' }]);
    probe.postMessage({ type: 'ping' });
    expect(got).toEqual([
      { type: 'beat', panel: 'chat' },
      { type: 'beat', panel: 'chat' },
    ]);
    a.stop();
  });

  it('docks back when the window says it is returning', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'chat', deps);
    a.leave();
    expect(shown('chat')).toBe(true);
    expect(useWorkspace.getState().popped.chat).toBeUndefined();
    vi.advanceTimersByTime(BEAT_MS * 3);
    expect(shown('chat')).toBe(true);
    a.stop();
    stop();
  });

  it('docks back when the window handle reports it closed', () => {
    const w = fakeWindow();
    vi.spyOn(window, 'open').mockReturnValue(w);
    const stop = startPopoutHost(SID, deps);
    openPanelWindow(SID, 'terminals');
    vi.advanceTimersByTime(CHECK_MS * 10);
    expect(shown('terminals')).toBe(false);
    w.closed = true;
    vi.advanceTimersByTime(CHECK_MS);
    expect(shown('terminals')).toBe(true);
    stop();
  });

  it('keeps the panel out when the window reloads', () => {
    const w = fakeWindow();
    vi.spyOn(window, 'open').mockReturnValue(w);
    const stop = startPopoutHost(SID, deps);
    openPanelWindow(SID, 'terminals');
    const first = startPanelAnnouncer(SID, 'terminals', deps);
    window.dispatchEvent(new Event('pagehide'));
    first.stop();
    vi.advanceTimersByTime(CHECK_MS);
    const second = startPanelAnnouncer(SID, 'terminals', deps);
    vi.advanceTimersByTime(GRACE_MS * 2);
    expect(shown('terminals')).toBe(false);
    second.stop();
    stop();
  });

  it('docks back after a goodbye with no new hello', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'chat', deps);
    window.dispatchEvent(new Event('pagehide'));
    a.stop();
    vi.advanceTimersByTime(GRACE_MS - CHECK_MS);
    expect(shown('chat')).toBe(false);
    vi.advanceTimersByTime(CHECK_MS * 2);
    expect(shown('chat')).toBe(true);
    stop();
  });

  it('clears a stale flag on load when no window answers', () => {
    useWorkspace.getState().popOut(SID, 'chat');
    const stop = startPopoutHost(SID, deps);
    expect(FakeChannel.sent.at(-1)?.data).toEqual({ type: 'ping' });
    vi.advanceTimersByTime(GRACE_MS - CHECK_MS);
    expect(shown('chat')).toBe(false);
    vi.advanceTimersByTime(CHECK_MS);
    expect(shown('chat')).toBe(true);
    stop();
  });

  it('keeps a flag on load when the window answers the ping', () => {
    useWorkspace.getState().popOut(SID, 'chat');
    const a = startPanelAnnouncer(SID, 'chat', deps);
    const stop = startPopoutHost(SID, deps);
    vi.advanceTimersByTime(GRACE_MS * 3);
    expect(shown('chat')).toBe(false);
    a.stop();
    stop();
  });

  it('docks panels of another session when the console switches session', () => {
    const w = fakeWindow();
    vi.spyOn(window, 'open').mockReturnValue(w);
    openPanelWindow(SID, 'terminals');
    const stop = startPopoutHost('ses-2', deps);
    expect(shown('terminals')).toBe(true);
    expect(w.closed).toBe(false);
    stop();
  });

  it('does not re-adopt a closing window from a late beat', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'chat', deps);
    const other = new FakeChannel(popoutChannelName(SID));
    a.leave();
    other.postMessage({ type: 'beat', panel: 'chat' });
    expect(shown('chat')).toBe(true);
    a.stop();
    stop();
  });
});

describe('leaving the panel route', () => {
  it('docks the panel when the panel page goes away without a new hello', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'chat', deps);
    expect(shown('chat')).toBe(false);
    a.stop();
    vi.advanceTimersByTime(GRACE_MS + CHECK_MS);
    expect(shown('chat')).toBe(true);
    stop();
  });

  it('keeps the panel out when a new panel page replaces the old one', () => {
    const stop = startPopoutHost(SID, deps);
    const a = startPanelAnnouncer(SID, 'chat', deps);
    a.stop();
    const b = startPanelAnnouncer(SID, 'chat', deps);
    vi.advanceTimersByTime(GRACE_MS * 3);
    expect(shown('chat')).toBe(false);
    b.stop();
    stop();
  });

  it('opens console pages in a new tab from a panel window and keeps the panel', () => {
    window.history.replaceState(null, '', '/sessions/ses-1/panel/chat');
    const tab = { opener: {} } as unknown as Window;
    const open = vi.spyOn(window, 'open').mockReturnValue(tab);
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(MemoryRouter, { initialEntries: ['/sessions/ses-1/panel/chat'] }, children);
    const { result } = renderHook(() => ({ go: useConsoleNavigate(), at: useLocation().pathname }), { wrapper });
    result.current.go('/playbooks');
    expect(open).toHaveBeenCalledWith('/playbooks', '_blank');
    expect(tab.opener).toBeNull();
    expect(result.current.at).toBe('/sessions/ses-1/panel/chat');
    window.history.replaceState(null, '', '/');
  });

  it('navigates in place from the console', () => {
    const open = vi.spyOn(window, 'open');
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(MemoryRouter, { initialEntries: ['/sessions/ses-1'] }, children);
    const { result, rerender } = renderHook(() => ({ go: useConsoleNavigate(), at: useLocation().pathname }), {
      wrapper,
    });
    result.current.go('/playbooks');
    rerender();
    expect(open).not.toHaveBeenCalled();
    expect(result.current.at).toBe('/playbooks');
  });
});

describe('openerShowsConsole', () => {
  const win = (pathname: string, closed = false) => ({ closed, location: { pathname } }) as unknown as Window;

  it('is true only while the opener shows this session console', () => {
    expect(openerShowsConsole(win('/sessions/ses-1'), SID)).toBe(true);
    expect(openerShowsConsole(win('/Sessions/ses-1/'), SID)).toBe(true);
    expect(openerShowsConsole(win('/sessions/ses-2'), SID)).toBe(false);
    expect(openerShowsConsole(win('/overview'), SID)).toBe(false);
    expect(openerShowsConsole(win('/sessions/ses-1/panel/chat'), SID)).toBe(false);
    expect(openerShowsConsole(win('/sessions/ses-1', true), SID)).toBe(false);
    expect(openerShowsConsole(null, SID)).toBe(false);
  });

  it('is false when the opener cannot be read', () => {
    const foreign = {
      closed: false,
      get location(): Location {
        throw new Error('cross origin');
      },
    } as unknown as Window;
    expect(openerShowsConsole(foreign, SID)).toBe(false);
  });
});
