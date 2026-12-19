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
  | 'plan';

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
];

export type TileId = string;
export interface Tile {
  panels: PanelId[];
  active: PanelId;
}
type Node = MosaicNode<TileId>;

type KindLayoutSpec = PanelId[][][]; // columns -> tiles -> tabs

export const KIND_LAYOUTS: Record<string, KindLayoutSpec> = {
  network: [
    [['agents'], ['feed']],
    [['findings', 'context'], ['terminals', 'browser']],
    [['chat', 'interceptions'], ['surface', 'coverage', 'loot', 'listeners', 'proxy']],
  ],
  code: [
    [['agents'], ['feed']],
    [['findings', 'context'], ['terminals', 'files']],
    [['chat'], ['reports']],
  ],
  mobile: [
    [['agents'], ['feed']],
    [['findings', 'context'], ['device']],
    [['chat'], ['terminals', 'files', 'reports']],
  ],
  osint: [
    [['agents'], ['feed']],
    [['intel', 'findings', 'context'], ['surface']],
    [['chat'], ['loot', 'reports']],
  ],
};
KIND_LAYOUTS.general = KIND_LAYOUTS.network!;

const UNIVERSAL_PANELS: PanelId[] = ['reports', 'files', 'plan'];

export const KIND_PANELS: Record<string, PanelId[]> = Object.fromEntries(
  Object.entries(KIND_LAYOUTS).map(([k, cols]) => [
    k,
    [...new Set([...cols.flat().flat(), ...UNIVERSAL_PANELS])],
  ]),
);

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
  const layout =
    columns.length <= 1
      ? columns[0]!
      : split('row', columns[0]!, foldTree(columns.slice(1), 'row'), 22);
  return { tiles, layout };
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
  percentages: number[] | null;
  rest: TileId[];
  restCount: number;
}

export interface PopPlace {
  tileId: TileId;
  index: number;
  split: SplitSpot | null;
}

export interface PoppedPanel {
  sessionId: string;
  place: PopPlace | null;
}

export type Popped = Partial<Record<PanelId, PoppedPanel>>;

export const PANEL_WINDOW_PATH = /^\/sessions\/[^/]+\/panel\/[^/]+\/?$/;

export function isPanelWindow(): boolean {
  return typeof window !== 'undefined' && PANEL_WINDOW_PATH.test(window.location.pathname);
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
      percentages: parent.splitPercentages ? [...parent.splitPercentages] : null,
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
  const sizes = (n: number) => (spot.percentages?.length === n ? spot.percentages : evenSplit(n));
  if (spot.restCount > 1) {
    if (!isSplitNode(target) || target.direction !== spot.direction || target.children.length !== spot.restCount) {
      return null;
    }
    const children = [...target.children];
    children.splice(Math.min(spot.index, children.length), 0, tileId);
    return replaceAt(layout, path, { ...target, children, splitPercentages: sizes(children.length) });
  }
  const children = spot.index === 0 ? [tileId, target] : [target, tileId];
  return replaceAt(layout, path, {
    type: 'split',
    direction: spot.direction,
    children,
    splitPercentages: sizes(2),
  });
}

type LayoutSlice = { layout: Node | null; tiles: Record<TileId, Tile>; maximized: TileId | null; popped: Popped };

function detach(s: LayoutSlice, sessionId: string, panel: PanelId): LayoutSlice {
  const existing = s.popped[panel];
  if (existing && !usedPanelSet(s.tiles).has(panel)) {
    return existing.sessionId === sessionId ? s : { ...s, popped: { ...s.popped, [panel]: { ...existing, sessionId } } };
  }
  const holder = Object.entries(s.tiles).find(([, t]) => t.panels.includes(panel));
  if (!holder) return { ...s, popped: { ...s.popped, [panel]: { sessionId, place: null } } };
  const [tileId, tile] = holder;
  const index = tile.panels.indexOf(panel);
  const maximized = s.maximized === tileId ? null : s.maximized;
  if (tile.panels.length > 1) {
    const panels = tile.panels.filter((p) => p !== panel);
    const active = tile.active === panel ? panels[Math.min(index, panels.length - 1)]! : tile.active;
    return {
      ...s,
      tiles: { ...s.tiles, [tileId]: { panels, active } },
      maximized,
      popped: { ...s.popped, [panel]: { sessionId, place: { tileId, index, split: null } } },
    };
  }
  const { layout, spot } = removeLeaf(s.layout, tileId);
  const tiles = { ...s.tiles };
  delete tiles[tileId];
  return {
    layout,
    tiles,
    maximized: keepMaximized(maximized, layout),
    popped: { ...s.popped, [panel]: { sessionId, place: { tileId, index: 0, split: spot } } },
  };
}

function attach(s: LayoutSlice, panel: PanelId): LayoutSlice {
  const entry = s.popped[panel];
  if (!entry) return s;
  const popped = { ...s.popped };
  delete popped[panel];
  if (usedPanelSet(s.tiles).has(panel)) return { ...s, popped };
  const place = entry.place;
  const leaves = s.layout ? getLeaves(s.layout) : [];
  if (place) {
    const tile = s.tiles[place.tileId];
    if (tile && leaves.includes(place.tileId)) {
      const panels = [...tile.panels];
      panels.splice(Math.min(place.index, panels.length), 0, panel);
      return {
        ...s,
        tiles: { ...s.tiles, [place.tileId]: { panels, active: panel } },
        maximized: s.maximized === place.tileId ? s.maximized : null,
        popped,
      };
    }
    if (place.split && s.layout && !s.tiles[place.tileId]) {
      const layout = insertLeaf(s.layout, place.tileId, place.split);
      if (layout) {
        return {
          layout,
          tiles: { ...s.tiles, [place.tileId]: { panels: [panel], active: panel } },
          maximized: null,
          popped,
        };
      }
    }
  }
  const tid = newTileId();
  return {
    tiles: { ...s.tiles, [tid]: { panels: [panel], active: panel } },
    layout: s.layout ? split('row', s.layout, tid, 74) : tid,
    maximized: null,
    popped,
  };
}

function slice(s: LayoutSlice): LayoutSlice {
  return { layout: s.layout, tiles: s.tiles, maximized: s.maximized, popped: s.popped };
}

function cleanPopped(raw: unknown, tiles: Record<TileId, Tile>): Popped {
  if (!raw || typeof raw !== 'object') return {};
  const used = usedPanelSet(tiles);
  const out: Popped = {};
  for (const [panel, entry] of Object.entries(raw as Record<string, unknown>)) {
    if (!SWAPPABLE.includes(panel as PanelId) || used.has(panel as PanelId)) continue;
    const e = entry as Partial<PoppedPanel> | null;
    if (!e || typeof e.sessionId !== 'string') continue;
    out[panel as PanelId] = { sessionId: e.sessionId, place: e.place ?? null };
  }
  return out;
}

export function poppedFor(popped: Popped, sessionId: string | null): PanelId[] {
  if (!sessionId) return [];
  return SWAPPABLE.filter((id) => popped[id]?.sessionId === sessionId);
}

function panelWindowSafeStorage(): Storage {
  const local = window.localStorage;
  return {
    get length() {
      return local.length;
    },
    key: (i: number) => local.key(i),
    clear: () => {
      if (!isPanelWindow()) local.clear();
    },
    getItem: (k: string) => local.getItem(k),
    setItem: (k: string, v: string) => {
      if (!isPanelWindow()) local.setItem(k, v);
    },
    removeItem: (k: string) => {
      if (!isPanelWindow()) local.removeItem(k);
    },
  };
}


interface WorkspaceState {
  kind: string;
  layout: Node | null;
  tiles: Record<TileId, Tile>;
  maximized: TileId | null;
  popped: Popped;
  popOut: (sessionId: string, id: PanelId) => void;
  dock: (id: PanelId) => void;
  dockAway: (sessionId: string) => void;
  setLayout: (n: Node | null) => void;
  reset: () => void;
  applyKind: (kind: string) => void;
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

export const useWorkspace = create<WorkspaceState>()(
  persist(
    (set) => ({
      kind: DEFAULT_KIND,
      layout: DEFAULT_LAYOUT,
      tiles: structuredClone(DEFAULT_TILES),
      maximized: null,
      popped: {},
      popOut: (sessionId, id) =>
        set((s) => {
          const next = detach(slice(s), sessionId, id);
          return next.popped === s.popped && next.tiles === s.tiles ? {} : next;
        }),
      dock: (id) => set((s) => (s.popped[id] ? attach(slice(s), id) : {})),
      dockAway: (sessionId) =>
        set((s) => {
          const away = SWAPPABLE.filter((id) => s.popped[id] && s.popped[id]!.sessionId !== sessionId);
          if (away.length === 0) return {};
          return away.reduce((acc, id) => attach(acc, id), slice(s));
        }),
      setLayout: (layout) =>
        set((s) => {
          const next = hasDuplicateLeaves(layout) ? dedupeLeaves(layout) : layout;
          return {
            layout: next,
            tiles: pruneTiles(s.tiles, next),
            maximized: keepMaximized(s.maximized, next),
          };
        }),
      reset: () =>
        set((s) => {
          const fresh: LayoutSlice = { ...defaultsForKind(s.kind), maximized: null, popped: {} };
          return SWAPPABLE.reduce(
            (acc, id) => (s.popped[id] ? detach(acc, s.popped[id]!.sessionId, id) : acc),
            fresh,
          );
        }),
      applyKind: (kind) =>
        set((s) => (kind === s.kind ? {} : { kind, ...defaultsForKind(kind), maximized: null, popped: {} })),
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
    }),
    {
      name: 'redcell.workspace.v7',
      storage: dedupedJSONStorage(panelWindowSafeStorage),
      partialize: (s) => ({ kind: s.kind, layout: s.layout, tiles: s.tiles, popped: s.popped }),
      merge: (persisted, current) => {
        const { maximized: _dropped, ...p } = (persisted ?? {}) as Partial<WorkspaceState>;
        const kind = p.kind ?? current.kind;
        const layout = p.layout !== undefined ? p.layout : current.layout;
        const tiles = p.tiles ?? current.tiles;
        if (!consistent(layout ?? null, tiles ?? {})) {
          return { ...current, ...p, kind, ...defaultsForKind(kind), maximized: null, popped: {} };
        }
        const maximized = keepMaximized(current.maximized, layout ?? null);
        const popped = cleanPopped(p.popped, tiles);
        return { ...current, ...p, kind, layout: layout ?? null, tiles, maximized, popped };
      },
    },
  ),
);

syncAcrossTabs(useWorkspace, {
  accept: (state) =>
    !isPanelWindow() && (state as Partial<WorkspaceState> | null)?.kind === useWorkspace.getState().kind,
});

export function usedPanels(tiles: Record<TileId, Tile>): Set<PanelId> {
  return usedPanelSet(tiles);
}
