import { useContext, useEffect, useMemo } from 'react';
import {
  Mosaic,
  MosaicContext,
  MosaicWindow,
  type MosaicPath,
} from 'react-mosaic-component';
import {
  panelsFor,
  PANEL_LABELS,
  SWAPPABLE,
  poppedFor,
  useWorkspace,
  usedPanels,
  viewOf,
  visiblePanels,
  withHidden,
  type PanelId,
  type TileId,
} from '@/store/workspace';
import { openPanelWindow } from '@/lib/popout';
import { Dropdown } from '@/components/ui/Dropdown';
import { Icon } from '@/components/ui/Icon';
import { Empty } from '@/components/ui/primitives';
import { useIsMobile } from '@/lib/useIsMobile';
import { useUI } from '@/store/ui';
import { usePendingApprovalCount, useSession } from '@/features/hooks';
import { PanelView } from './panels/PanelView';
import { MobileWorkspace } from './MobileWorkspace';

const TYPING_TARGET =
  'input, textarea, select, [contenteditable]:not([contenteditable="false"]), .xterm';
const OPEN_POPUP = '[role="dialog"], [role="menu"], [role="listbox"]';
const WINDOW_PREFIX = 'window:';

function isTyping(el: Element | null): boolean {
  return !!el?.closest(TYPING_TARGET);
}

function popupOpen(): boolean {
  if (document.querySelector('[aria-haspopup][aria-expanded="true"], [aria-modal="true"]')) return true;
  return Array.from(document.querySelectorAll(OPEN_POPUP)).some((el) => el.getClientRects().length > 0);
}

function useEscapeRestores(active: boolean, restore: () => void) {
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (isTyping(e.target instanceof Element ? e.target : null) || isTyping(document.activeElement)) return;
      if (popupOpen()) return;
      restore();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [active, restore]);
}

function TileToolbar({ tileId, path }: { tileId: TileId; path: MosaicPath }) {
  const { mosaicActions } = useContext(MosaicContext);
  const tiles = useWorkspace((s) => s.tiles);
  const setActive = useWorkspace((s) => s.setActive);
  const closeTab = useWorkspace((s) => s.closeTab);
  const addTab = useWorkspace((s) => s.addTab);
  const maximized = useWorkspace((s) => s.maximized === tileId);
  const toggleMaximize = useWorkspace((s) => s.toggleMaximize);
  const popped = useWorkspace((s) => s.popped);
  const sessionId = useUI((s) => s.activeSessionId);
  const runId = useUI((s) => s.activeRunId);
  const isMobile = useIsMobile();
  const { data: session } = useSession(sessionId);
  const pendingApprovals = usePendingApprovalCount(session && session.status !== 'planning' ? sessionId : null);
  const deviceAvailable = session?.kind === 'mobile';
  const kindPanels = panelsFor(session);
  const tile = tiles[tileId];
  if (!tile) return <div className="tiletb" />;
  const shown = visiblePanels(tile, popped, sessionId);
  const current = shown.includes(tile.active) ? tile.active : shown[0] ?? tile.active;
  const hasHidden = shown.length < tile.panels.length;

  const addable = SWAPPABLE.filter(
    (id) =>
      !usedPanels(tiles).has(id) &&
      !popped[id] &&
      (id !== 'device' || deviceAvailable) &&
      (!kindPanels || kindPanels.includes(id)),
  );
  const inWindows = poppedFor(popped, sessionId);
  const menu = [
    ...addable.map((id) => ({ value: id as string, label: `Add ${PANEL_LABELS[id]}` })),
    ...inWindows.map((id) => ({ value: `${WINDOW_PREFIX}${id}`, label: `Go to ${PANEL_LABELS[id]} window` })),
  ];
  const windowRun = runId ?? session?.activeRunId ?? null;
  const openWindow = (id: PanelId) => {
    if (sessionId) openPanelWindow(sessionId, id, windowRun);
  };
  const closeTile = () => {
    if (!hasHidden) {
      mosaicActions.remove(path);
      return;
    }
    for (const p of shown) closeTab(tileId, p);
  };

  return (
    <div className="tiletb">
      <div
        className="ptabs"
        onDoubleClick={(e) => {
          if (e.target === e.currentTarget) toggleMaximize(tileId);
        }}
      >
        {shown.map((p) => (
          <span key={p} className={`ptab${p === current ? ' on' : ''}`}>
            <button
              type="button"
              className="ptab-label"
              aria-pressed={p === current}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={() => setActive(tileId, p)}
            >
              {PANEL_LABELS[p]}
              {p === 'interceptions' && pendingApprovals > 0 ? (
                <span className="ptab-badge" aria-label={`${pendingApprovals} pending approvals`}>
                  {pendingApprovals}
                </span>
              ) : null}
            </button>
            <button type="button"

              className="tabx"
              aria-label={`Close ${PANEL_LABELS[p]}`}
              onMouseDown={(e) => e.stopPropagation()}
              onClick={(e) => {
                e.stopPropagation();
                if (tile.panels.length > 1) closeTab(tileId, p);
                else closeTile();
              }}
            >
              <Icon name="close" size={11} />
            </button>
          </span>
        ))}
      </div>
      <div className="tiletb-ctl" onMouseDown={(e) => e.stopPropagation()}>
        {!isMobile && sessionId && (
          <button
            type="button"
            className="tiletb-btn"
            data-tip="Open panel in a new window"
            aria-label="Open panel in a new window"
            onClick={() => openWindow(current)}
          >
            <Icon name="popout" size={13} />
          </button>
        )}
        <button
          type="button"
          className="tiletb-btn"
          data-tip={maximized ? 'Restore panel' : 'Maximize panel'}
          aria-label={maximized ? 'Restore panel' : 'Maximize panel'}
          aria-pressed={maximized}
          onClick={() => toggleMaximize(tileId)}
        >
          <Icon name={maximized ? 'restore' : 'maximize'} size={13} />
        </button>
        {menu.length > 0 && (
          <Dropdown
            align="right"
            width={210}
            options={menu}
            onChange={(v) => {
              if (v.startsWith(WINDOW_PREFIX)) openWindow(v.slice(WINDOW_PREFIX.length) as PanelId);
              else addTab(tileId, v as PanelId);
            }}
            label="Add a tab to this panel"
            trigger={
              <span className="tiletb-btn" data-tip="Add a tab to this panel">
                <Icon name="plus" size={13} />
              </span>
            }
          />
        )}
        <button type="button" className="tiletb-btn" data-tip="Close panel" aria-label="Close panel" onClick={closeTile}>
          <Icon name="close" size={13} />
        </button>
      </div>
    </div>
  );
}

export function Workspace() {
  const isMobile = useIsMobile();
  const layout = useWorkspace((s) => s.layout);
  const tiles = useWorkspace((s) => s.tiles);
  const setLayout = useWorkspace((s) => s.setLayout);
  const storedMax = useWorkspace((s) => s.maximized);
  const popped = useWorkspace((s) => s.popped);
  const restore = useWorkspace((s) => s.restore);
  const sessionId = useUI((s) => s.activeSessionId);
  const view = useMemo(() => viewOf(layout, tiles, popped, sessionId), [layout, tiles, popped, sessionId]);
  const maximized = storedMax != null && view.hidden.some((h) => h.tileId === storedMax) ? null : storedMax;

  useEscapeRestores(!isMobile && maximized != null, restore);

  if (isMobile) return <MobileWorkspace />;

  return (
    <div className="relative h-full">
      {view.layout ? (
        <Mosaic<TileId>
          className={maximized ? 'mosaic-steel is-maxed' : 'mosaic-steel'}
          value={view.layout}
          onChange={(n) => setLayout(withHidden(n, view.hidden))}
          renderTile={(tileId, path) => {
            const tile = tiles[tileId];
            const shown = tile ? visiblePanels(tile, popped, sessionId) : [];
            const active = tile && shown.includes(tile.active) ? tile.active : (shown[0] ?? tile?.active ?? 'agents');
            return (
              <MosaicWindow<TileId>
                path={path}
                className={tileId === maximized ? 'tile-max' : undefined}
                draggable={maximized == null}
                title={PANEL_LABELS[active]}
                renderToolbar={() => (
                  <div style={{ display: 'flex', width: '100%', height: '100%' }}>
                    <TileToolbar tileId={tileId} path={path} />
                  </div>
                )}
              >
                <PanelView id={active} />
              </MosaicWindow>
            );
          }}
        />
      ) : (
        <Empty>All panels closed. Use "Add panel" in the header.</Empty>
      )}
    </div>
  );
}
