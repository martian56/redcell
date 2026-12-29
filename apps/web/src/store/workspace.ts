import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import {
  createRemoveUpdate,
  getLeaves,
  isSplitNode,
  isTabsNode,
  updateTree,
  type MosaicNode,
  type MosaicPath,
} from 'react-mosaic-component';
import { matchPath } from 'react-router-dom';
import { dedupedJSONStorage, syncAcrossTabs } from './persistSync';

export type PanelId =
  | 'agents'
  | 'feed'
  | 'findings'
  | 'terminals'
  | 'context'
  | 'listeners'
  | 'proxy'
  | 'chat'
  | 'surface'
  | 'loot'
  | 'reports'
  | 'browser'
  | 'device'
  | 'files'
  | 'intel'
  | 'coverage'
  | 'interceptions'
  | 'plan'
  | 'settings';

export const PANEL_LABELS: Record<PanelId, string> = {
  agents: 'Agents',
  feed: 'Activity',
  findings: 'Findings',
  terminals: 'Terminals',
  context: 'Context',
  listeners: 'Listeners',
  proxy: 'Proxy',
  chat: 'Chat',
  surface: 'Attack surface',
  loot: 'Loot & creds',
  reports: 'Reports',
  browser: 'Browser',
  device: 'Device',
  files: 'Files',
  intel: 'Intel',
  coverage: 'Coverage',
  interceptions: 'Interceptions',
  plan: 'Plan',
  settings: 'Session settings',
};

export const SWAPPABLE: PanelId[] = [
  'agents',
  'feed',
  'findings',
  'terminals',
  'context',
  'chat',
  'surface',
  'loot',
  'listeners',
  'proxy',
  'reports',
  'browser',
  'device',
  'files',
  'intel',
  'coverage',
  'interceptions',
  'plan',
  'settings',
];

export type TileId = string;
export interface Tile {
  panels: PanelId[];
  active: PanelId;
}
type Node = MosaicNode<TileId>;

type KindLayoutSpec = PanelId[][][]; // columns -> tiles -> tabs

function chatBeside(...tabs: PanelId[]): KindLayoutSpec {
  return [[['chat']], [tabs]];
}

export const KIND_LAYOUTS: Record<string, KindLayoutSpec> = {
  network: chatBeside(
    'feed', 'agents', 'findings', 'context', 'terminals', 'browser',
    'interceptions', 'surface', 'coverage', 'loot', 'listeners', 'proxy',
  ),
  code: chatBeside('feed', 'agents', 'findings', 'context', 'terminals', 'files', 'reports'),
  mobile: chatBeside('feed', 'agents', 'findings', 'context', 'device', 'terminals', 'files', 'reports'),
  osint: chatBeside('feed', 'agents', 'intel', 'findings', 'context', 'surface', 'loot', 'reports'),
};
KIND_LAYOUTS.general = KIND_LAYOUTS.network!;

export const PLANNING_KIND = 'planning';

const UNIVERSAL_PANELS: PanelId[] = ['reports', 'files', 'plan', 'settings'];

export const KIND_PANELS: Record<string, PanelId[]> = {
  ...Object.fromEntries(
    Object.entries(KIND_LAYOUTS).map(([k, cols]) => [
      k,
      [...new Set([...cols.flat().flat(), ...UNIVERSAL_PANELS])],
    ]),
  ),
  [PLANNING_KIND]: ['chat', 'settings', 'feed', 'files'],
};

KIND_LAYOUTS[PLANNING_KIND] = [[['chat']]];

export function panelsFor(session: { kind: string; status: string } | undefined): PanelId[] | null {
  if (!session) return null;
  return KIND_PANELS[session.status === PLANNING_KIND ? PLANNING_KIND : session.kind] ?? null;
}

function split(direction: 'row' | 'column', first: Node, second: Node, firstPct: number): Node {
  return { type: 'split', direction, children: [first, second], splitPercentages: [firstPct, 100 - firstPct] };
}

function foldTree(nodes: Node[], direction: 'row' | 'column'): Node {
  return nodes.reduce((acc, node, i) =>
    i === 0 ? node : split(direction, acc, node, (i / (i + 1)) * 100));
}

function buildFromSpec(kind: string, spec: KindLayoutSpec): { tiles: Record<TileId, Tile>; layout: Node } {
  const tiles: Record<TileId, Tile> = {};
  const columns: Node[] = spec.map((col, ci) =>
    foldTree(
      col.map((tabs, ti) => {
        const id = `${kind}-${ci}-${ti}`;
        tiles[id] = { panels: [...tabs], active: tabs[0]! };
        return id;
      }),
      'column',
    ),
  );
  return { tiles, layout: foldTree(columns, 'row') };
}

const DEFAULT_KIND = 'network';
const _NET = buildFromSpec(DEFAULT_KIND, KIND_LAYOUTS[DEFAULT_KIND]!);
const DEFAULT_TILES = _NET.tiles;
const DEFAULT_LAYOUT = _NET.layout;

function defaultsForKind(kind: string): { tiles: Record<TileId, Tile>; layout: Node } {
  const k = KIND_LAYOUTS[kind] ? kind : DEFAULT_KIND;
  return buildFromSpec(k, KIND_LAYOUTS[k]!);
}

function newTileId(): TileId {
  return 'tile-' + Math.random().toString(36).slice(2, 9);
}

function hasDuplicateLeaves(node: Node | null): boolean {
  if (node == null) return false;
  const leaves = getLeaves(node);
  return new Set(leaves).size !== leaves.length;
}

function dedupeLeaves(node: Node | null, seen: Set<TileId> = new Set()): Node | null {
  if (node == null) return null;
  if (isSplitNode(node)) {
    const children = node.children
      .map((c) => dedupeLeaves(c, seen))
      .filter((c): c is Node => c != null);
    if (children.length === 0) return null;
    if (children.length === 1) return children[0]!;
    if (children.length === node.children.length) return { ...node, children };
    return { type: 'split', direction: node.direction, children };
  }
  if (isTabsNode(node)) {
    const tabs = node.tabs.filter((t) => {
      if (seen.has(t)) return false;
      seen.add(t);
      return true;
    });
    if (tabs.length === 0) return null;
    if (tabs.length === 1) return tabs[0]!;
    return { type: 'tabs', tabs, activeTabIndex: Math.min(node.activeTabIndex, tabs.length - 1) };
  }
  if (seen.has(node)) return null;
  seen.add(node);
  return node;
}

function usedPanelSet(tiles: Record<TileId, Tile>): Set<PanelId> {
  return new Set(Object.values(tiles).flatMap((t) => t.panels));
}

function pruneTiles(tiles: Record<TileId, Tile>, layout: Node | null): Record<TileId, Tile> {
  const leaves = new Set(layout ? getLeaves(layout) : []);
  const out: Record<TileId, Tile> = {};
  for (const id of leaves) if (tiles[id]) out[id] = tiles[id]!;
  return out;
}

function consistent(layout: Node | null, tiles: Record<TileId, Tile>): boolean {
  if (layout == null) return Object.keys(tiles).length === 0;
  if (hasDuplicateLeaves(layout)) return false;
  const leaves = getLeaves(layout);
  return leaves.every((id) => tiles[id] && tiles[id]!.panels.length > 0);
}

export interface SplitSpot {
  direction: 'row' | 'column';
  index: number;
  share: number | null;
  rest: TileId[];
  restCount: number;
}

export interface PoppedPanel {
  sessionId: string;
}

export type Popped = Partial<Record<PanelId, PoppedPanel>>;

export const PANEL_WINDOW_ROUTE = '/sessions/:id/panel/:panel';

export function matchPanelWindow(pathname: string) {
  return matchPath({ path: PANEL_WINDOW_ROUTE, caseSensitive: false, end: true }, pathname);
}

export function isPanelWindow(): boolean {
  return typeof window !== 'undefined' && matchPanelWindow(window.location.pathname) != null;
}

function findPath(node: Node | null, leaf: TileId, path: MosaicPath = []): MosaicPath | null {
  if (node == null) return null;
  if (isSplitNode(node)) {
    for (let i = 0; i < node.children.length; i++) {
      const found = findPath(node.children[i]!, leaf, [...path, i]);
      if (found) return found;
    }
    return null;
  }
  if (isTabsNode(node)) {
    const i = node.tabs.indexOf(leaf);
    return i >= 0 ? [...path, i] : null;
  }
  return node === leaf ? path : null;
}

function nodeAt(node: Node, path: MosaicPath): Node | null {
  let cur: Node | null = node;
  for (const i of path) {
    if (cur == null) return null;
    if (isSplitNode(cur)) cur = cur.children[i] ?? null;
    else if (isTabsNode(cur)) cur = cur.tabs[i] ?? null;
    else return null;
  }
  return cur;
}

function replaceAt(node: Node, path: MosaicPath, next: Node): Node {
  if (path.length === 0) return next;
  const [head, ...tail] = path;
  if (!isSplitNode(node)) return node;
  const children = node.children.map((c, i) => (i === head ? replaceAt(c, tail, next) : c));
  return { ...node, children };
}

function removeLeaf(layout: Node | null, tileId: TileId): { layout: Node | null; spot: SplitSpot | null } {
  const path = layout ? findPath(layout, tileId) : null;
  if (!layout || !path) return { layout, spot: null };
  if (path.length === 0) return { layout: null, spot: null };
  const parent = nodeAt(layout, path.slice(0, -1));
  const index = path[path.length - 1]!;
  const next = updateTree(layout, [createRemoveUpdate(layout, path)]);
  if (!parent || !isSplitNode(parent)) return { layout: next, spot: null };
  return {
    layout: next,
    spot: {
      direction: parent.direction,
      index,
      share: parent.splitPercentages?.[index] ?? null,
      rest: getLeaves(parent).filter((id) => id !== tileId),
      restCount: parent.children.length - 1,
    },
  };
}

function sameLeaves(node: Node, want: Set<TileId>): boolean {
  const leaves = getLeaves(node);
  return leaves.length === want.size && leaves.every((id) => want.has(id));
}

function findNodeWithLeaves(node: Node, want: Set<TileId>, path: MosaicPath = []): MosaicPath | null {
  if (sameLeaves(node, want)) return path;
  if (!isSplitNode(node)) return null;
  for (let i = 0; i < node.children.length; i++) {
    const found = findNodeWithLeaves(node.children[i]!, want, [...path, i]);
    if (found) return found;
  }
  return null;
}

function evenSplit(count: number): number[] {
  return Array.from({ length: count }, () => 100 / count);
}

function insertLeaf(layout: Node, tileId: TileId, spot: SplitSpot): Node | null {
  if (spot.rest.length === 0) return null;
  const path = findNodeWithLeaves(layout, new Set(spot.rest));
  if (!path) return null;
  const target = nodeAt(layout, path)!;
  if (spot.restCount > 1) {
    if (!isSplitNode(target) || target.direction !== spot.direction || target.children.length !== spot.restCount) {
      return null;
    }
    const share = spot.share ?? 100 / (spot.restCount + 1);
    const sizes = (target.splitPercentages ?? evenSplit(target.children.length)).map((p) => (p * (100 - share)) / 100);
    const children = [...target.children];
    const at = Math.min(spot.index, children.length);
    children.splice(at, 0, tileId);
    sizes.splice(at, 0, share);
    return replaceAt(layout, path, { ...target, children, splitPercentages: sizes });
  }
  const share = spot.share ?? 50;
  const first = spot.index === 0;
  return replaceAt(layout, path, {
    type: 'split',
    direction: spot.direction,
    children: first ? [tileId, target] : [target, tileId],
    splitPercentages: first ? [share, 100 - share] : [100 - share, share],
  });
}

export function poppedFor(popped: Popped, sessionId: string | null): PanelId[] {
  if (!sessionId) return [];
  return SWAPPABLE.filter((id) => popped[id]?.sessionId === sessionId);
}

export function visiblePanels(tile: Tile, popped: Popped, sessionId: string | null): PanelId[] {
  return tile.panels.filter((p) => sessionId == null || popped[p]?.sessionId !== sessionId);
}

export interface HiddenTile {
  tileId: TileId;
  spot: SplitSpot | null;
}

export interface WorkspaceView {
  layout: Node | null;
  hidden: HiddenTile[];
}

export function viewOf(
  layout: Node | null,
  tiles: Record<TileId, Tile>,
  popped: Popped,
  sessionId: string | null,
): WorkspaceView {
  const hidden: HiddenTile[] = [];
  if (layout == null) return { layout, hidden };
  let view: Node | null = layout;
  for (const tileId of getLeaves(layout)) {
    const tile = tiles[tileId];
    if (!tile || visiblePanels(tile, popped, sessionId).length > 0) continue;
    const removed = removeLeaf(view, tileId);
    view = removed.layout;
    hidden.push({ tileId, spot: removed.spot });
  }
  return { layout: view, hidden };
}

export function withHidden(view: Node | null, hidden: HiddenTile[]): Node | null {
  let out = view;
  for (const { tileId, spot } of [...hidden].reverse()) {
    if (out != null && getLeaves(out).includes(tileId)) continue;
    const placed = out != null && spot ? insertLeaf(out, tileId, spot) : null;
    out = placed ?? (out != null ? split('row', out, tileId, 74) : tileId);
  }
  return out;
}

const STORAGE_KEY = 'redcell.workspace.v8';
const SINGLE_LAYOUT_KEY = 'redcell.workspace.v7';
let lastStorageRaw: string | null = null;

function panelWindowSafeStorage(): Storage {
  const local = window.localStorage;
  return {
    get length() {
      return local.length;
    },
    key: (i: number) => local.key(i),
    clear: () => {
      if (!isPanelWindow()) {
        local.clear();
        lastStorageRaw = null;
      }
    },
    getItem: (k: string) => local.getItem(k) ?? (k === STORAGE_KEY ? local.getItem(SINGLE_LAYOUT_KEY) : null),
    setItem: (k: string, v: string) => {
      if (!isPanelWindow()) {
        local.setItem(k, v);
        if (k === STORAGE_KEY) lastStorageRaw = v;
      }
    },
    removeItem: (k: string) => {
      if (!isPanelWindow()) {
        local.removeItem(k);
        if (k === STORAGE_KEY) lastStorageRaw = null;
      }
    },
  };
}

export interface Arrangement {
  kind: string;
  layout: Node | null;
  tiles: Record<TileId, Tile>;
}

export interface SavedArrangement extends Arrangement {
  at: number;
}

export const MAX_SAVED_SESSIONS = 30;

interface WorkspaceState extends Arrangement {
  sessionId: string | null;
  saved: Record<string, SavedArrangement>;
  dropped: string[];
  carried: Arrangement | null;
  maximized: TileId | null;
  popped: Popped;
  openSession: (sessionId: string | null, options?: { fresh?: boolean }) => void;
  forgetSession: (sessionId: string) => void;
  popOut: (sessionId: string, id: PanelId) => void;
  dock: (id: PanelId) => void;
  dockAway: (sessionId: string) => void;
  setLayout: (n: Node | null) => void;
  reset: () => void;
  applyKind: (kind: string) => void;
  adoptKind: (kind: string) => void;
  freshLayout: (kind: string) => void;
  addPanelAsTile: (id: PanelId) => void;
  showPanel: (id: PanelId) => void;
  addTab: (tileId: TileId, id: PanelId) => void;
  closeTab: (tileId: TileId, id: PanelId) => void;
  setActive: (tileId: TileId, id: PanelId) => void;
  revealPanel: (id: PanelId, hostTileId?: TileId) => void;
  toggleMaximize: (tileId: TileId) => void;
  restore: () => void;
}

function holderOf(tiles: Record<TileId, Tile>, id: PanelId): TileId | undefined {
  return Object.keys(tiles).find((k) => tiles[k]!.panels.includes(id));
}

export function hiddenByMaximize(state: Pick<WorkspaceState, 'tiles' | 'maximized'>, id: PanelId): boolean {
  if (state.maximized == null) return false;
  const holder = holderOf(state.tiles, id);
  return holder != null && holder !== state.maximized;
}

function keepMaximized(maximized: TileId | null, layout: Node | null): TileId | null {
  if (maximized == null || layout == null) return null;
  return getLeaves(layout).includes(maximized) ? maximized : null;
}

function arrangementOf({ kind, layout, tiles }: Arrangement): Arrangement {
  return { kind, layout, tiles };
}

function usable(value: unknown): value is Arrangement {
  const a = value as Partial<Arrangement> | null | undefined;
  if (!a || typeof a.kind !== 'string' || a.layout === undefined || !a.tiles) return false;
  return consistent(a.layout, a.tiles);
}

function savedFor(saved: Record<string, SavedArrangement>, sessionId: string): SavedArrangement | undefined {
  return Object.hasOwn(saved, sessionId) ? saved[sessionId] : undefined;
}

const MAX_DROPPED_IDS = 10 * MAX_SAVED_SESSIONS;

function remember(
  { saved, dropped }: Pick<WorkspaceState, 'saved' | 'dropped'>,
  sessionId: string,
  arrangement: Arrangement,
  touch: boolean,
): Pick<WorkspaceState, 'saved' | 'dropped'> {
  const known = savedFor(saved, sessionId);
  const newest = Math.max(0, ...Object.values(saved).map((a) => a.at));
  const at = known && !touch ? known.at : Math.max(Date.now(), newest + 1);
  const next = { ...saved, [sessionId]: { ...arrangementOf(arrangement), at } };
  const oldestFirst = Object.keys(next).sort((a, b) => next[a]!.at - next[b]!.at);
  const aged = oldestFirst.slice(0, -MAX_SAVED_SESSIONS);
  for (const id of aged) delete next[id];
  const gone = [...dropped.filter((id) => id !== sessionId), ...aged].slice(-MAX_DROPPED_IDS);
  return { saved: next, dropped: gone };
}

function withSaved(s: WorkspaceState, patch: Partial<WorkspaceState>): Partial<WorkspaceState> {
  if (s.sessionId == null || !('kind' in patch || 'layout' in patch || 'tiles' in patch)) return patch;
  if (!savedFor(s.saved, s.sessionId) && !s.dropped.includes(s.sessionId)) return patch;
  return { ...patch, ...remember(s, s.sessionId, { ...s, ...patch }, false) };
}

function sameSaved(a: SavedArrangement | undefined, b: SavedArrangement | undefined): boolean {
  if (a === b) return true;
  if (!a || !b) return false;
  return (
    a.at === b.at &&
    a.kind === b.kind &&
    JSON.stringify(a.layout) === JSON.stringify(b.layout) &&
    JSON.stringify(a.tiles) === JSON.stringify(b.tiles)
  );
}

type Write = (change: (s: WorkspaceState) => Partial<WorkspaceState>) => void;

function savedPerSession(actions: (set: Write, write: Write) => WorkspaceState): (write: Write) => WorkspaceState {
  return (write) => {
    const writeOnStored: Write = (change) =>
      write((s) => {
        const stored = storedNow();
        const ownStored = stored && s.sessionId != null ? savedFor(stored.saved, s.sessionId) : undefined;
        const ownKnown = s.sessionId != null ? savedFor(s.saved, s.sessionId) : undefined;
        const newer = ownStored && !sameSaved(ownKnown, ownStored) ? ownStored : null;
        const adopted = newer
          ? { ...arrangementOf(newer), maximized: keepMaximized(s.maximized, newer.layout) }
          : null;
        return { ...stored, ...adopted, ...change({ ...s, ...stored, ...adopted }) };
      });
    return actions((change) => writeOnStored((s) => withSaved(s, change(s))), writeOnStored);
  };
}

type PersistedWorkspace = Pick<WorkspaceState, 'saved' | 'carried'> & Partial<Pick<WorkspaceState, 'dropped'>>;

function usablePart(persisted: unknown): Required<PersistedWorkspace> {
  const p = (persisted ?? {}) as Partial<PersistedWorkspace>;
  return {
    saved: Object.fromEntries(
      Object.entries(p.saved ?? {}).filter(([, a]) => usable(a) && typeof a.at === 'number'),
    ),
    carried: usable(p.carried) ? arrangementOf(p.carried) : null,
    dropped: Array.isArray(p.dropped) ? p.dropped : [],
  };
}

function storedNow(): PersistedWorkspace | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === lastStorageRaw) return null;
    if (!raw) {
      lastStorageRaw = null;
      return null;
    }
    const parsed = usablePart((JSON.parse(raw) as { state?: unknown }).state);
    lastStorageRaw = raw;
    return parsed;
  } catch {
    return null;
  }
}

export const useWorkspace = create<WorkspaceState>()(
  persist(
    savedPerSession((set, write) => ({
      kind: DEFAULT_KIND,
      layout: DEFAULT_LAYOUT,
      tiles: structuredClone(DEFAULT_TILES),
      sessionId: null,
      saved: {},
      dropped: [],
      carried: null,
      maximized: null,
      popped: {},
      openSession: (sessionId, { fresh = false } = {}) =>
        write((s) => {
          if (sessionId === s.sessionId) return {};
          if (sessionId == null) return { sessionId, maximized: null };
          const known = savedFor(s.saved, sessionId);
          const carried = fresh ? null : s.carried;
          const next = arrangementOf(
            known ?? carried ?? { kind: PLANNING_KIND, ...defaultsForKind(PLANNING_KIND) },
          );
          return {
            ...next,
            sessionId,
            ...remember(s, sessionId, next, true),
            carried: fresh || known ? s.carried : null,
            maximized: null,
          };
        }),
      forgetSession: (sessionId) =>
        write((s) => {
          if (!savedFor(s.saved, sessionId) && !s.dropped.includes(sessionId)) return {};
          const saved = { ...s.saved };
          delete saved[sessionId];
          return { saved, dropped: s.dropped.filter((id) => id !== sessionId) };
        }),
      popOut: (sessionId, id) =>
        set((s) => {
          if (s.popped[id]?.sessionId === sessionId) return {};
          const holder = holderOf(s.tiles, id);
          return {
            popped: { ...s.popped, [id]: { sessionId } },
            maximized: holder != null && s.maximized === holder ? null : s.maximized,
          };
        }),
      dock: (id) =>
        set((s) => {
          if (!s.popped[id]) return {};
          const popped = { ...s.popped };
          const elsewhere = s.sessionId != null && s.popped[id]!.sessionId !== s.sessionId;
          delete popped[id];
          if (elsewhere) return { popped };
          const holder = holderOf(s.tiles, id);
          if (holder) return { popped, maximized: s.maximized != null && s.maximized !== holder ? null : s.maximized };
          const tid = newTileId();
          return {
            popped,
            tiles: { ...s.tiles, [tid]: { panels: [id], active: id } },
            layout: s.layout ? split('row', s.layout, tid, 74) : tid,
            maximized: null,
          };
        }),
      dockAway: (sessionId) =>
        set((s) => {
          const away = SWAPPABLE.filter((id) => s.popped[id] && s.popped[id]!.sessionId !== sessionId);
          if (away.length === 0) return {};
          const popped = { ...s.popped };
          for (const id of away) delete popped[id];
          return { popped };
        }),
      setLayout: (layout) =>
        set((s) => {
          if (layout && getLeaves(layout).some((id) => !s.tiles[id])) return {};
          const next = hasDuplicateLeaves(layout) ? dedupeLeaves(layout) : layout;
          return {
            layout: next,
            tiles: pruneTiles(s.tiles, next),
            maximized: keepMaximized(s.maximized, next),
          };
        }),
      reset: () => set((s) => ({ ...defaultsForKind(s.kind), maximized: null })),
      applyKind: (kind) =>
        set((s) => (kind === s.kind ? {} : { kind, ...defaultsForKind(kind), maximized: null })),
      adoptKind: (kind) => set((s) => (kind === s.kind ? {} : { kind })),
      freshLayout: (kind) => set(() => ({ kind, ...defaultsForKind(kind), maximized: null })),
      addPanelAsTile: (id) =>
        set((s) => {
          if (usedPanelSet(s.tiles).has(id) || s.popped[id]) return {};
          const tid = newTileId();
          return {
            tiles: { ...s.tiles, [tid]: { panels: [id], active: id } },
            layout: s.layout ? split('row', s.layout, tid, 74) : tid,
            maximized: null,
          };
        }),
      showPanel: (id) =>
        set((s) => {
          if (s.popped[id]) return {};
          if (usedPanelSet(s.tiles).has(id)) {
            const holder = s.maximized ? s.tiles[s.maximized] : undefined;
            return holder && !holder.panels.includes(id) ? { maximized: null } : {};
          }
          const tid = newTileId();
          return {
            tiles: { ...s.tiles, [tid]: { panels: [id], active: id } },
            layout: s.layout ? split('row', s.layout, tid, 72) : tid,
            maximized: null,
          };
        }),
      addTab: (tileId, id) =>
        set((s) => {
          if (usedPanelSet(s.tiles).has(id) || s.popped[id]) return {};
          const t = s.tiles[tileId];
          if (!t) return {};
          return { tiles: { ...s.tiles, [tileId]: { panels: [...t.panels, id], active: id } } };
        }),
      closeTab: (tileId, id) =>
        set((s) => {
          const t = s.tiles[tileId];
          if (!t) return {};
          const panels = t.panels.filter((p) => p !== id);
          if (panels.length === 0) return {};
          const active = t.active === id ? panels[0]! : t.active;
          return { tiles: { ...s.tiles, [tileId]: { panels, active } } };
        }),
      setActive: (tileId, id) =>
        set((s) => {
          const t = s.tiles[tileId];
          if (!t) return {};
          return { tiles: { ...s.tiles, [tileId]: { ...t, active: id } } };
        }),
      revealPanel: (id, hostTileId) =>
        set((s) => {
          if (s.popped[id]) return {};
          const unhide = (tileId: TileId) => (s.maximized != null && s.maximized !== tileId ? null : s.maximized);
          const holder = holderOf(s.tiles, id);
          if (holder) {
            const t = s.tiles[holder]!;
            const maximized = unhide(holder);
            if (t.active === id && maximized === s.maximized) return {};
            const tiles = t.active === id ? s.tiles : { ...s.tiles, [holder]: { ...t, active: id } };
            return { tiles, maximized };
          }
          const host = hostTileId ? s.tiles[hostTileId] : undefined;
          if (hostTileId && host) {
            return {
              tiles: { ...s.tiles, [hostTileId]: { panels: [...host.panels, id], active: id } },
              maximized: unhide(hostTileId),
            };
          }
          const tid = newTileId();
          return {
            tiles: { ...s.tiles, [tid]: { panels: [id], active: id } },
            layout: s.layout ? split('row', s.layout, tid, 72) : tid,
            maximized: null,
          };
        }),
      toggleMaximize: (tileId) =>
        set((s) => {
          if (s.maximized === tileId) return { maximized: null };
          return s.tiles[tileId] ? { maximized: tileId } : {};
        }),
      restore: () => set((s) => (s.maximized == null ? {} : { maximized: null })),
    })),
    {
      name: STORAGE_KEY,
      version: 1,
      storage: dedupedJSONStorage<PersistedWorkspace>(panelWindowSafeStorage),
      partialize: (s): PersistedWorkspace => ({
        saved: s.saved,
        carried: s.carried,
        ...(s.dropped.length > 0 && { dropped: s.dropped }),
      }),
      migrate: (old, version) =>
        version === 0 ? { saved: {}, carried: old as Arrangement } : (old as PersistedWorkspace),
      merge: (persisted, current) => {
        lastStorageRaw = window.localStorage.getItem(STORAGE_KEY);
        const { saved, carried, dropped } = usablePart(persisted);
        const own = current.sessionId != null ? savedFor(saved, current.sessionId) : undefined;
        const live = arrangementOf(own ?? current);
        return { ...current, ...live, saved, carried, dropped, maximized: keepMaximized(current.maximized, live.layout) };
      },
    },
  ),
);

syncAcrossTabs(useWorkspace, { accept: () => !isPanelWindow() });

export function usedPanels(tiles: Record<TileId, Tile>): Set<PanelId> {
  return usedPanelSet(tiles);
}
