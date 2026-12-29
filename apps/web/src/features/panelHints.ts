import { useEffect } from 'react';
import type { EventMsg } from '@redcell/api-client';
import { useApi } from '@/lib/api';
import { useIsMobile } from '@/lib/useIsMobile';
import { useUI } from '@/store/ui';
import {
  KIND_PANELS,
  PANEL_LABELS,
  SWAPPABLE,
  hiddenByMaximize,
  useWorkspace,
  usedPanels,
  visiblePanels,
  type PanelId,
  type Popped,
  type Tile,
  type TileId,
} from '@/store/workspace';
import { notifyToast } from '@/components/ui/toast';

export interface PanelHint {
  panel: PanelId;
  reason: string;
}

export function parsePanelHint(text: string): PanelHint | null {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return null;
  }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const { panel, reason } = raw as { panel?: unknown; reason?: unknown };
  if (typeof panel !== 'string' || !SWAPPABLE.includes(panel as PanelId)) return null;
  return { panel: panel as PanelId, reason: typeof reason === 'string' ? reason.trim() : '' };
}

export type Placement =
  | { action: 'visible' }
  | { action: 'activate'; tileId: TileId }
  | { action: 'tab'; tileId: TileId }
  | { action: 'tile' }
  | { action: 'skip' };

const HOSTS: Partial<Record<PanelId, PanelId[]>> = {
  browser: ['terminals', 'proxy', 'interceptions', 'device', 'files'],
  terminals: ['browser', 'listeners', 'device', 'files', 'proxy'],
  device: ['terminals', 'browser', 'files'],
  findings: ['context', 'intel', 'loot', 'reports', 'plan'],
  plan: ['context', 'findings', 'intel', 'reports'],
};

const PROTECTED: PanelId[] = ['chat'];
const MAX_AUTO_TILES = 3;

function displayedPanel(tile: Tile, popped: Popped, sessionId: string | null): PanelId | null {
  const shown = visiblePanels(tile, popped, sessionId);
  if (shown.length === 0) return null;
  return shown.includes(tile.active) ? tile.active : shown[0]!;
}

export function placePanel(
  tiles: Record<TileId, Tile>,
  panel: PanelId,
  popped: Popped = {},
  sessionId: string | null = null,
): Placement {
  const entries = Object.entries(tiles).flatMap(([tileId, tile]) => {
    const active = displayedPanel(tile, popped, sessionId);
    return active ? [{ tileId, tile, active }] : [];
  });
  const holder = entries.find((e) => e.tile.panels.includes(panel));
  if (holder) {
    if (holder.active === panel) return { action: 'visible' };
    if (PROTECTED.includes(holder.active)) return { action: 'skip' };
    return { action: 'activate', tileId: holder.tileId };
  }
  for (const related of HOSTS[panel] ?? []) {
    const host = entries.find((e) => e.tile.panels.includes(related) && !PROTECTED.includes(e.active));
    if (host) return { action: 'tab', tileId: host.tileId };
  }
  if (entries.length >= MAX_AUTO_TILES) {
    const fallback =
      entries.find((e) => !PROTECTED.includes(e.active) && e.active !== 'feed') ??
      entries.find((e) => !PROTECTED.includes(e.active));
    return fallback ? { action: 'tab', tileId: fallback.tileId } : { action: 'skip' };
  }
  return { action: 'tile' };
}

const RESPECT_CLOSE: PanelId[] = ['plan', 'findings'];
const handled = new Set<string>();
const closed = new Set<string>();
let stopTracking: (() => void) | null = null;

function closedKey(sessionId: string | null, panel: PanelId): string {
  return `${sessionId ?? ''}:${panel}`;
}

function trackCloses() {
  if (stopTracking) return;
  stopTracking = useWorkspace.subscribe((s, prev) => {
    if (s.tiles === prev.tiles || s.kind !== prev.kind || s.sessionId !== prev.sessionId) return;
    const now = usedPanels(s.tiles);
    for (const p of usedPanels(prev.tiles)) if (!now.has(p) && !s.popped[p]) closed.add(closedKey(s.sessionId, p));
  });
}

export function resetPanelHints() {
  handled.clear();
  closed.clear();
  stopTracking?.();
  stopTracking = null;
}

function isTextEntry(el: Element | null): el is HTMLElement {
  if (!(el instanceof HTMLElement)) return false;
  if (el.isContentEditable || el instanceof HTMLTextAreaElement) return true;
  if (!(el instanceof HTMLInputElement)) return false;
  return !['button', 'checkbox', 'radio', 'submit', 'reset', 'range', 'color', 'file', 'image'].includes(el.type);
}

function keepingFocus(act: () => void) {
  const prev = typeof document === 'undefined' ? null : document.activeElement;
  act();
  if (!isTextEntry(prev)) return;
  setTimeout(() => {
    if (prev.isConnected && document.activeElement !== prev) prev.focus({ preventScroll: true });
  }, 0);
}

export function applyPanelHint(e: EventMsg, runId: string, kind: string | undefined): boolean {
  if (e.type !== 'panel_hint' || e.runId !== runId) return false;
  const ui = useUI.getState();
  if (!ui.autoOpenPanels || ui.activeRunId !== runId) return false;
  const hint = parsePanelHint(e.text);
  if (!hint) return false;
  const ws = useWorkspace.getState();
  if (!kind || ws.kind !== kind || !KIND_PANELS[kind]?.includes(hint.panel)) return false;
  if (ws.popped[hint.panel]) return false;
  const key = `${runId}:${hint.panel}`;
  if (handled.has(key)) return false;
  handled.add(key);
  if (RESPECT_CLOSE.includes(hint.panel) && closed.has(closedKey(ws.sessionId, hint.panel))) return false;

  const place = placePanel(ws.tiles, hint.panel, ws.popped, ws.sessionId);
  if (place.action === 'skip') return false;
  if (place.action === 'visible' && !hiddenByMaximize(ws, hint.panel)) return false;
  keepingFocus(() => ws.revealPanel(hint.panel, place.action === 'tab' ? place.tileId : undefined));
  const title = `${PANEL_LABELS[hint.panel]} panel opened`;
  notifyToast({ title: hint.reason ? `${title}: ${hint.reason}` : title, tone: 'info' });
  return true;
}

export function usePanelHints(runId: string | null, kind: string | undefined) {
  const api = useApi();
  const isMobile = useIsMobile();

  useEffect(() => {
    trackCloses();
  }, []);

  useEffect(() => {
    if (!runId || !kind || isMobile) return;
    let active = true;
    const unsub = api.events.subscribe(runId, (e) => {
      if (active) applyPanelHint(e, runId, kind);
    });
    return () => {
      active = false;
      unsub();
    };
  }, [api, runId, kind, isMobile]);
}
