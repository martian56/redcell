import { useCallback } from 'react';
import { matchPath, useNavigate } from 'react-router-dom';
import { SWAPPABLE, isPanelWindow, matchPanelWindow, useWorkspace, type PanelId } from '@/store/workspace';
import { toast } from '@/components/ui/toast';
import { useUI } from '@/store/ui';

export type PopoutMessage =
  | { type: 'hello' | 'beat' | 'bye' | 'return'; panel: PanelId }
  | { type: 'focus'; panel: PanelId; messageId?: string; approvalId?: string; runId?: string }
  | { type: 'ping' };

type ChannelLike = Pick<BroadcastChannel, 'postMessage' | 'close'> & {
  onmessage: ((e: MessageEvent) => void) | null;
};
type ChannelCtor = new (name: string) => ChannelLike;

export interface PopoutDeps {
  Channel?: ChannelCtor;
  now?: () => number;
}

export const BEAT_MS = 2000;
export const CHECK_MS = 1000;
export const GRACE_MS = 4000;

export function panelWindowPath(sessionId: string, panel: PanelId): string {
  return `/sessions/${encodeURIComponent(sessionId)}/panel/${panel}`;
}

export function panelWindowName(sessionId: string, panel: PanelId): string {
  return `redcell-panel-${sessionId.replace(/[^\w-]/g, '_')}-${panel}`;
}

export function popoutChannelName(sessionId: string): string {
  return `redcell.popout.${sessionId}`;
}

export function parsePopoutMessage(data: unknown): PopoutMessage | null {
  if (!data || typeof data !== 'object') return null;
  const { type, panel, messageId, approvalId, runId } = data as {
    type?: unknown;
    panel?: unknown;
    messageId?: unknown;
    approvalId?: unknown;
    runId?: unknown;
  };
  if (type === 'ping') return { type };
  if (type !== 'hello' && type !== 'beat' && type !== 'bye' && type !== 'return' && type !== 'focus') return null;
  if (typeof panel !== 'string' || !SWAPPABLE.includes(panel as PanelId)) return null;
  if (type === 'focus') {
    const out: Extract<PopoutMessage, { type: 'focus' }> = { type, panel: panel as PanelId };
    if (typeof messageId === 'string' && messageId) out.messageId = messageId;
    if (typeof approvalId === 'string' && approvalId) out.approvalId = approvalId;
    if (typeof runId === 'string' && runId) out.runId = runId;
    return out;
  }
  return { type, panel: panel as PanelId };
}

function channelCtor(deps?: PopoutDeps): ChannelCtor | null {
  if (deps?.Channel) return deps.Channel;
  return typeof BroadcastChannel === 'undefined' ? null : BroadcastChannel;
}

const handles = new Map<string, Window>();

export function forgetPanelWindows(): void {
  handles.clear();
}

function windowFeatures(): string {
  const width = Math.min(1200, Math.max(640, window.screen.availWidth - 120));
  const height = Math.min(820, Math.max(420, window.screen.availHeight - 120));
  const left = Math.max(0, window.screenX + 60);
  const top = Math.max(0, window.screenY + 60);
  return `popup,width=${width},height=${height},left=${left},top=${top}`;
}

function showsPanel(w: Window, sessionId: string, panel: PanelId): boolean {
  try {
    const match = matchPanelWindow(w.location.pathname);
    return match?.params.id === sessionId && match.params.panel === panel;
  } catch {
    return false;
  }
}

function askToFocus(
  sessionId: string,
  panel: PanelId,
  deps?: PopoutDeps,
  messageId?: string | null,
  approvalId?: string | null,
  runId?: string | null,
) {
  const Channel = channelCtor(deps);
  if (!Channel) return;
  const channel = new Channel(popoutChannelName(sessionId));
  channel.postMessage({
    type: 'focus',
    panel,
    ...(messageId ? { messageId } : {}),
    ...(approvalId ? { approvalId } : {}),
    ...(approvalId && runId ? { runId } : {}),
  } satisfies PopoutMessage);
  channel.close();
}

export function openPanelWindow(
  sessionId: string,
  panel: PanelId,
  runId?: string | null,
  deps?: PopoutDeps,
  messageId?: string | null,
  approvalId?: string | null,
): boolean {
  const name = panelWindowName(sessionId, panel);
  const known = handles.get(name);
  if (known && !known.closed) {
    known.focus();
    askToFocus(sessionId, panel, deps, messageId, approvalId, runId);
    useWorkspace.getState().popOut(sessionId, panel);
    return true;
  }
  const w = window.open('', name, windowFeatures());
  if (!w) {
    toast('The browser blocked the new window. Allow pop-ups for this site and try again.', 'warning');
    return false;
  }
  if (showsPanel(w, sessionId, panel)) {
    askToFocus(sessionId, panel, deps, messageId, approvalId, runId);
  } else {
    const query = new URLSearchParams();
    if (runId) query.set('run', runId);
    if (messageId) query.set('ask', messageId);
    if (approvalId) query.set('approve', approvalId);
    const search = query.toString();
    w.location.replace(panelWindowPath(sessionId, panel) + (search ? `?${search}` : ''));
  }
  handles.set(name, w);
  w.focus();
  useWorkspace.getState().popOut(sessionId, panel);
  return true;
}

export function startPopoutHost(sessionId: string, deps?: PopoutDeps): () => void {
  const now = deps?.now ?? Date.now;
  const Channel = channelCtor(deps);
  const ws = useWorkspace;
  ws.getState().dockAway(sessionId);

  const started = now();
  const seen = new Map<PanelId, number>();
  const left = new Map<PanelId, number>();
  const quiet = new Map<PanelId, number>();

  const dock = (panel: PanelId) => {
    handles.delete(panelWindowName(sessionId, panel));
    seen.delete(panel);
    left.delete(panel);
    quiet.set(panel, now() + GRACE_MS);
    ws.getState().dock(panel);
  };

  const channel = Channel ? new Channel(popoutChannelName(sessionId)) : null;
  if (channel) {
    channel.onmessage = (e: MessageEvent) => {
      const m = parsePopoutMessage(e.data);
      if (!m || m.type === 'ping') return;
      const t = now();
      if (m.type === 'hello' || m.type === 'beat') {
        if (m.type === 'beat' && (quiet.get(m.panel) ?? 0) > t) return;
        quiet.delete(m.panel);
        seen.set(m.panel, t);
        left.delete(m.panel);
        ws.getState().popOut(sessionId, m.panel);
      } else if (m.type === 'bye') {
        left.set(m.panel, t);
      } else if (m.type === 'return' && ws.getState().popped[m.panel]?.sessionId === sessionId) {
        dock(m.panel);
      }
    };
  }

  const check = () => {
    const t = now();
    channel?.postMessage({ type: 'ping' } satisfies PopoutMessage);
    const popped = ws.getState().popped;
    for (const panel of SWAPPABLE) {
      if (popped[panel]?.sessionId !== sessionId) continue;
      const handle = handles.get(panelWindowName(sessionId, panel));
      if (handle?.closed) {
        dock(panel);
        continue;
      }
      const gone = left.get(panel);
      if (gone != null) {
        if (t - gone >= GRACE_MS) dock(panel);
        continue;
      }
      if (!handle && t - Math.max(started, seen.get(panel) ?? 0) >= GRACE_MS) dock(panel);
    }
  };

  check();
  const timer = setInterval(check, CHECK_MS);
  return () => {
    clearInterval(timer);
    channel?.close();
  };
}

export interface PanelAnnouncer {
  leave: () => void;
  stop: () => void;
}

export function startPanelAnnouncer(
  sessionId: string,
  panel: PanelId,
  deps?: PopoutDeps,
  onRun?: (runId: string) => void,
): PanelAnnouncer {
  const Channel = channelCtor(deps);
  const channel = Channel ? new Channel(popoutChannelName(sessionId)) : null;
  let leaving = false;
  const send = (type: 'hello' | 'beat' | 'bye' | 'return') => {
    if (leaving && (type === 'hello' || type === 'beat')) return;
    channel?.postMessage({ type, panel } satisfies PopoutMessage);
  };
  if (channel) {
    channel.onmessage = (e: MessageEvent) => {
      const m = parsePopoutMessage(e.data);
      if (m?.type === 'ping') send('beat');
      else if (m?.type === 'focus' && m.panel === panel) {
        window.focus();
        if (m.runId) onRun?.(m.runId);
        if (m.messageId) useUI.getState().focusQuestion(m.messageId);
        if (m.approvalId) useUI.getState().focusApproval(m.approvalId);
      }
    };
  }
  const onHide = () => send('bye');
  const onShow = (e: PageTransitionEvent) => {
    if (e.persisted) send('hello');
  };
  window.addEventListener('pagehide', onHide);
  window.addEventListener('pageshow', onShow);
  send('hello');
  const timer = setInterval(() => send('beat'), BEAT_MS);
  return {
    leave: () => {
      send('return');
      leaving = true;
    },
    stop: () => {
      send('bye');
      clearInterval(timer);
      window.removeEventListener('pagehide', onHide);
      window.removeEventListener('pageshow', onShow);
      channel?.close();
    },
  };
}

export function openInNewTab(to: string): boolean {
  const w = window.open(to, '_blank');
  if (!w) {
    toast('The browser blocked the new window. Allow pop-ups for this site and try again.', 'warning');
    return false;
  }
  w.opener = null;
  return true;
}

export function useConsoleNavigate(): (to: string) => void {
  const navigate = useNavigate();
  return useCallback(
    (to: string) => {
      if (isPanelWindow()) openInNewTab(to);
      else navigate(to);
    },
    [navigate],
  );
}

export function openerShowsConsole(opener: Window | null, sessionId: string): boolean {
  if (!opener || opener.closed) return false;
  try {
    const match = matchPath({ path: '/sessions/:id', caseSensitive: false, end: true }, opener.location.pathname);
    return match?.params.id === sessionId;
  } catch {
    return false;
  }
}
