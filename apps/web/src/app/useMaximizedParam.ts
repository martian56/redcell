import { useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { Session } from '@redcell/api-client';
import { SWAPPABLE, panelsFor, useWorkspace, visiblePanels, type PanelId } from '@/store/workspace';
import { useIsMobile } from '@/lib/useIsMobile';
import { writeUrlParams } from '@/lib/urlState';

export const MAX_PARAM = 'max';

function maximizedPanel({ maximized, tiles, popped, sessionId }: ReturnType<typeof useWorkspace.getState>): PanelId | null {
  const tile = maximized ? tiles[maximized] : undefined;
  if (!tile) return null;
  const shown = visiblePanels(tile, popped, sessionId);
  return shown.includes(tile.active) ? tile.active : (shown[0] ?? null);
}

function maximizePanel(panel: string | null, session: Session | undefined): string | null {
  const ws = useWorkspace.getState();
  if (panel === null) {
    ws.restore();
    return null;
  }
  const id = SWAPPABLE.find((p) => p === panel);
  const allowed = panelsFor(session);
  if (id && !ws.popped[id] && (!allowed || allowed.includes(id)) && (id !== 'device' || session?.kind === 'mobile')) {
    ws.revealPanel(id);
    const { tiles, maximized, toggleMaximize } = useWorkspace.getState();
    const holder = Object.keys(tiles).find((t) => tiles[t]!.panels.includes(id));
    if (holder && holder !== maximized) toggleMaximize(holder);
  }
  return maximizedPanel(useWorkspace.getState());
}

export function useMaximizedParam(session: Session | undefined, ready: boolean) {
  const location = useLocation();
  const navigate = useNavigate();
  const isMobile = useIsMobile();
  const shown = useWorkspace(maximizedPanel);
  const asked = new URLSearchParams(location.search).get(MAX_PARAM);
  const sessionId = session?.id ?? null;
  const seen = useRef<{ sessionId: string | null; asked: string | null; shown: string | null } | null>(null);
  const latest = useRef({ location, navigate, session });
  latest.current = { location, navigate, session };

  useEffect(() => {
    if (!ready || isMobile) return;
    const before = seen.current?.sessionId === sessionId ? seen.current : null;
    let now: string | null = shown;
    if (!before || before.asked !== asked) {
      if (asked !== shown) now = maximizePanel(asked, latest.current.session);
    } else if (before.shown === shown) return;
    seen.current = { sessionId, asked, shown: now };
    if (now !== asked) writeUrlParams(latest.current.location, latest.current.navigate, { [MAX_PARAM]: now }, 'replace');
  }, [ready, isMobile, sessionId, asked, shown]);
}
