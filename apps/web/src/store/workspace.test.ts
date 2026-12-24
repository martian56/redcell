import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getLeaves } from 'react-mosaic-component';
import { arrangeTiles } from '@/test/arrangeTiles';
import {
  KIND_LAYOUTS,
  isPanelWindow,
  panelsFor,
  poppedFor,
  useWorkspace,
  usedPanels,
  viewOf,
  visiblePanels,
  withHidden,
} from './workspace';

beforeEach(() => {
  useWorkspace.setState({ popped: {}, saved: {}, carried: null, sessionId: null });
  useWorkspace.getState().openSession('ses-1');
  useWorkspace.getState().applyKind('network');
  useWorkspace.getState().reset();
  arrangeTiles();
});

function tileWith(panel: string): string {
  const entry = Object.entries(useWorkspace.getState().tiles).find(([, t]) => t.panels.includes(panel as never));
  if (!entry) throw new Error(`no tile with ${panel}`);
  return entry[0];
}

function savedAs(state: object): string {
  const { at } = useWorkspace.getState().saved['ses-1']!;
  return JSON.stringify({ state: { saved: { 'ses-1': { ...state, at } }, carried: null }, version: 1 });
}

describe('useWorkspace', () => {
  it('resets to tiles that contain the default panels', () => {
    const used = usedPanels(useWorkspace.getState().tiles);
    expect(used.has('agents')).toBe(true);
    expect(used.has('findings')).toBe(true);
    expect(getLeaves(useWorkspace.getState().layout).length).toBeGreaterThan(0);
  });

  it('addPanelAsTile grafts a new tile for an unused panel', () => {
    useWorkspace.getState().addPanelAsTile('reports');
    const s = useWorkspace.getState();
    expect(usedPanels(s.tiles).has('reports')).toBe(true);
    const entry = Object.entries(s.tiles).find(([, t]) => t.panels.includes('reports'));
    expect(entry?.[1].panels).toEqual(['reports']);
    expect(getLeaves(s.layout)).toContain(entry?.[0]);
  });

  it('addPanelAsTile is a no-op when the panel is already visible', () => {
    const before = useWorkspace.getState().layout;
    useWorkspace.getState().addPanelAsTile('findings');
    expect(useWorkspace.getState().layout).toBe(before);
  });

  it('addTab adds a panel as a tab to an existing tile and activates it', () => {
    const id = tileWith('agents');
    useWorkspace.getState().addTab(id, 'reports');
    const t = useWorkspace.getState().tiles[id]!;
    expect(t.panels).toContain('reports');
    expect(t.active).toBe('reports');
  });

  it('setActive switches the active tab', () => {
    const id = tileWith('loot');
    useWorkspace.getState().setActive(id, 'loot');
    expect(useWorkspace.getState().tiles[id]!.active).toBe('loot');
  });

  it('closeTab removes a panel but keeps the tile while others remain', () => {
    const id = tileWith('proxy');
    useWorkspace.getState().closeTab(id, 'proxy');
    const t = useWorkspace.getState().tiles[id]!;
    expect(t.panels).not.toContain('proxy');
    expect(t.panels.length).toBeGreaterThan(0);
  });

  it('setLayout prunes duplicate leaves so mosaic never gets a bad tree', () => {
    const id = tileWith('agents');
    useWorkspace.getState().setLayout({ type: 'split', direction: 'row', children: [id, id], splitPercentages: [50, 50] });
    expect(getLeaves(useWorkspace.getState().layout)).toEqual([id]);
  });

  it('setLayout prunes tiles that are no longer in the layout', () => {
    const id = tileWith('agents');
    useWorkspace.getState().setLayout(id);
    expect(Object.keys(useWorkspace.getState().tiles)).toEqual([id]);
  });

  it('applyKind swaps to the kind default and hides irrelevant panels', () => {
    useWorkspace.getState().applyKind('code');
    const used = usedPanels(useWorkspace.getState().tiles);
    expect(used.has('reports')).toBe(true);
    expect(used.has('proxy')).toBe(false);
    expect(used.has('browser')).toBe(false);
  });

  describe('maximize', () => {
    it('maximizes a tile and toggles back to none', () => {
      const id = tileWith('chat');
      useWorkspace.getState().toggleMaximize(id);
      expect(useWorkspace.getState().maximized).toBe(id);
      useWorkspace.getState().toggleMaximize(id);
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('ignores tiles that do not exist', () => {
      useWorkspace.getState().toggleMaximize('tile-missing');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('restores the exact layout, tiles and active tabs', () => {
      const id = tileWith('loot');
      useWorkspace.getState().setActive(id, 'proxy');
      const { layout, tiles } = useWorkspace.getState();
      useWorkspace.getState().toggleMaximize(id);
      expect(useWorkspace.getState().layout).toBe(layout);
      useWorkspace.getState().restore();
      const s = useWorkspace.getState();
      expect(s.maximized).toBeNull();
      expect(s.layout).toBe(layout);
      expect(s.tiles).toBe(tiles);
      expect(s.tiles[id]!.active).toBe('proxy');
    });

    it('maximizing another tile moves the maximize to it', () => {
      const a = tileWith('chat');
      const b = tileWith('agents');
      useWorkspace.getState().toggleMaximize(a);
      useWorkspace.getState().toggleMaximize(b);
      expect(useWorkspace.getState().maximized).toBe(b);
    });

    it('clears when the maximized tile is removed from the layout', () => {
      const id = tileWith('chat');
      const other = tileWith('agents');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().setLayout(other);
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('stays when the layout changes but keeps the maximized tile', () => {
      const id = tileWith('chat');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().setLayout(id);
      expect(useWorkspace.getState().maximized).toBe(id);
    });

    it('closing the whole layout clears it', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().setLayout(null);
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('adding a tab to the maximized tile keeps it maximized', () => {
      const id = tileWith('agents');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().addTab(id, 'reports');
      expect(useWorkspace.getState().maximized).toBe(id);
      expect(useWorkspace.getState().tiles[id]!.active).toBe('reports');
    });

    it('closing a tab that is not the last keeps it maximized', () => {
      const id = tileWith('proxy');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().closeTab(id, 'proxy');
      expect(useWorkspace.getState().maximized).toBe(id);
    });

    it('adding a panel as a new tile restores so the new tile is visible', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().addPanelAsTile('reports');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('showing a panel that lives in a hidden tile restores', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().showPanel('findings');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('showing a panel already in the maximized tile keeps it', () => {
      const id = tileWith('chat');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().showPanel('chat');
      expect(useWorkspace.getState().maximized).toBe(id);
    });

    it('revealPanel activates a panel in a hidden group and restores', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      const id = tileWith('browser');
      useWorkspace.getState().revealPanel('browser');
      expect(useWorkspace.getState().maximized).toBeNull();
      expect(useWorkspace.getState().tiles[id]!.active).toBe('browser');
    });

    it('revealPanel restores for a panel that is already active in a hidden group', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      const tiles = useWorkspace.getState().tiles;
      useWorkspace.getState().revealPanel('findings');
      expect(useWorkspace.getState().maximized).toBeNull();
      expect(useWorkspace.getState().tiles).toBe(tiles);
    });

    it('revealPanel keeps the maximize for a panel in the maximized group', () => {
      const id = tileWith('loot');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().revealPanel('proxy');
      expect(useWorkspace.getState().maximized).toBe(id);
      expect(useWorkspace.getState().tiles[id]!.active).toBe('proxy');
    });

    it('revealPanel is a no-op for an active panel when nothing is maximized', () => {
      const tiles = useWorkspace.getState().tiles;
      useWorkspace.getState().revealPanel('findings');
      expect(useWorkspace.getState().tiles).toBe(tiles);
    });

    it('revealPanel adds a tab to a host group and restores when it is hidden', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      const host = tileWith('agents');
      useWorkspace.getState().revealPanel('reports', host);
      const s = useWorkspace.getState();
      expect(s.tiles[host]).toEqual({ panels: ['agents', 'reports'], active: 'reports' });
      expect(s.maximized).toBeNull();
    });

    it('revealPanel adds a tab to the maximized group and keeps it', () => {
      const host = tileWith('agents');
      useWorkspace.getState().toggleMaximize(host);
      useWorkspace.getState().revealPanel('reports', host);
      expect(useWorkspace.getState().maximized).toBe(host);
    });

    it('revealPanel opens a new group for an absent panel and restores', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().revealPanel('reports');
      expect(usedPanels(useWorkspace.getState().tiles).has('reports')).toBe(true);
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('reset and applyKind clear it', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().reset();
      expect(useWorkspace.getState().maximized).toBeNull();
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().applyKind('code');
      expect(useWorkspace.getState().maximized).toBeNull();
    });
  });

  describe('pop out', () => {
    const SID = 'ses-1';

    function view(sessionId: string | null = SID) {
      const { layout, tiles, popped } = useWorkspace.getState();
      return viewOf(layout, tiles, popped, sessionId);
    }

    function shown(tileId: string, sessionId: string | null = SID) {
      const { tiles, popped } = useWorkspace.getState();
      return visiblePanels(tiles[tileId]!, popped, sessionId);
    }

    it('hides the tab in this session and leaves the shared layout alone', () => {
      const id = tileWith('loot');
      const { layout, tiles } = useWorkspace.getState();
      useWorkspace.getState().popOut(SID, 'loot');
      const s = useWorkspace.getState();
      expect(s.layout).toBe(layout);
      expect(s.tiles).toBe(tiles);
      expect(shown(id)).not.toContain('loot');
      expect(shown(id, 'ses-2')).toContain('loot');
      expect(poppedFor(s.popped, SID)).toEqual(['loot']);
    });

    it('docking shows the tab again in the same group and position', () => {
      const id = tileWith('loot');
      const before = shown(id);
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().dock('loot');
      expect(shown(id)).toEqual(before);
      expect(useWorkspace.getState().popped).toEqual({});
    });

    it('returns two tabs of one group in their original order', () => {
      const id = tileWith('loot');
      const before = shown(id);
      useWorkspace.getState().popOut(SID, 'coverage');
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().dock('coverage');
      useWorkspace.getState().dock('loot');
      expect(shown(id)).toEqual(before);
    });

    it('hides a group whose tabs are all in windows and puts it back in the same split', () => {
      const id = tileWith('agents');
      const { layout } = useWorkspace.getState();
      useWorkspace.getState().popOut(SID, 'agents');
      const v = view();
      expect(getLeaves(v.layout)).not.toContain(id);
      expect(withHidden(v.layout, v.hidden)).toEqual(layout);
      useWorkspace.getState().dock('agents');
      expect(view().layout).toEqual(layout);
    });

    it('keeps a hidden group when the visible layout is edited', () => {
      const agents = tileWith('agents');
      const feed = tileWith('feed');
      useWorkspace.getState().popOut(SID, 'agents');
      const v = view();
      const root = v.layout as { children: unknown[] };
      useWorkspace.getState().setLayout(withHidden(root.children[1] as never, v.hidden));
      const leaves = getLeaves(useWorkspace.getState().layout);
      expect(leaves).toContain(agents);
      expect(leaves).not.toContain(feed);
      expect(useWorkspace.getState().tiles[agents]).toEqual({ panels: ['agents'], active: 'agents' });
    });

    it('keeps resizes made in the view when the hidden group is put back', () => {
      useWorkspace.getState().popOut(SID, 'agents');
      const v = view();
      const resized = { ...(v.layout as object), splitPercentages: [30, 70] } as never;
      const full = withHidden(resized, v.hidden) as { splitPercentages: number[] };
      expect(full.splitPercentages).toEqual([30, 70]);
    });

    it('keeps adds and hints from duplicating a popped out panel', () => {
      useWorkspace.getState().popOut(SID, 'loot');
      const before = useWorkspace.getState();
      useWorkspace.getState().addPanelAsTile('loot');
      useWorkspace.getState().showPanel('loot');
      useWorkspace.getState().addTab(tileWith('chat'), 'loot');
      useWorkspace.getState().revealPanel('loot');
      useWorkspace.getState().revealPanel('loot', tileWith('chat'));
      expect(useWorkspace.getState().tiles).toBe(before.tiles);
      expect(useWorkspace.getState().layout).toBe(before.layout);
    });

    it('popping out of a maximized group restores the layout', () => {
      useWorkspace.getState().toggleMaximize(tileWith('loot'));
      useWorkspace.getState().popOut(SID, 'loot');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('popping out of another group keeps the maximize', () => {
      const id = tileWith('chat');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().popOut(SID, 'loot');
      expect(useWorkspace.getState().maximized).toBe(id);
    });

    it('docking into a group hidden by maximize restores so the panel is visible', () => {
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().dock('loot');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('docking into the maximized group keeps the maximize', () => {
      const id = tileWith('loot');
      useWorkspace.getState().popOut(SID, 'proxy');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().dock('proxy');
      expect(useWorkspace.getState().maximized).toBe(id);
    });

    it('docking a panel that is no longer in the layout adds it as a group', () => {
      useWorkspace.getState().popOut(SID, 'proxy');
      useWorkspace.getState().closeTab(tileWith('proxy'), 'proxy');
      useWorkspace.getState().dock('proxy');
      const holder = tileWith('proxy');
      expect(useWorkspace.getState().tiles[holder]).toEqual({ panels: ['proxy'], active: 'proxy' });
    });

    it('dockAway forgets other sessions without touching the layout', () => {
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().popOut('ses-2', 'chat');
      const { layout, tiles } = useWorkspace.getState();
      useWorkspace.getState().dockAway('ses-2');
      const s = useWorkspace.getState();
      expect(s.popped).toEqual({ chat: { sessionId: 'ses-2' } });
      expect(s.layout).toBe(layout);
      expect(s.tiles).toBe(tiles);
    });

    it('reset and applyKind keep every panel in the layout and the popped flags', () => {
      useWorkspace.getState().popOut(SID, 'chat');
      useWorkspace.getState().reset();
      expect(usedPanels(useWorkspace.getState().tiles).has('chat')).toBe(true);
      expect(useWorkspace.getState().popped.chat).toEqual({ sessionId: SID });
    });
  });

  describe('popped panels across tabs and windows', () => {
    const KEY = 'redcell.workspace.v8';
    let writes: string[];

    beforeEach(() => {
      writes = [];
      const original = Storage.prototype.setItem;
      vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, k: string, v: string) {
        if (k === KEY) writes.push(v);
        return original.call(this, k, v);
      });
    });

    afterEach(() => {
      vi.restoreAllMocks();
      window.history.replaceState(null, '', '/');
    });

    function saved() {
      const { kind, layout, tiles } = useWorkspace.getState();
      return structuredClone({ kind, layout, tiles });
    }

    function otherTabSaves(state: object) {
      const value = savedAs(state);
      localStorage.setItem(KEY, value);
      window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: value, storageArea: localStorage }));
    }

    it('popping out and docking never write the shared layout', () => {
      useWorkspace.getState().popOut('ses-1', 'agents');
      useWorkspace.getState().popOut('ses-1', 'loot');
      useWorkspace.getState().dock('agents');
      useWorkspace.getState().dockAway('ses-2');
      expect(writes).toEqual([]);
    });

    it('a tab on another session of the same kind keeps every panel and its add entries', () => {
      useWorkspace.getState().popOut('ses-a', 'chat');
      const stored = JSON.parse(localStorage.getItem(KEY)!).state.saved['ses-1'];
      expect(stored.popped).toBeUndefined();
      const { layout, tiles } = stored;
      const other = viewOf(layout, tiles, {}, 'ses-b');
      expect(getLeaves(other.layout)).toEqual(getLeaves(layout));
      expect(visiblePanels(tiles[tileWith('chat')], {}, 'ses-b')).toContain('chat');
      expect(visiblePanels(tiles[tileWith('chat')], useWorkspace.getState().popped, 'ses-b')).toContain('chat');
    });

    it('keeps this tab popped panels when another tab saves a layout', () => {
      useWorkspace.getState().popOut('ses-1', 'loot');
      const next = saved();
      const id = tileWith('proxy');
      next.tiles[id] = { ...next.tiles[id]!, active: 'listeners' };
      otherTabSaves(next);
      expect(useWorkspace.getState().tiles[id]!.active).toBe('listeners');
      expect(useWorkspace.getState().popped.loot).toEqual({ sessionId: 'ses-1' });
    });

    it('ignores popped flags saved by an earlier build', async () => {
      const state = { ...saved(), popped: { chat: { sessionId: 'ses-1', place: null } } };
      localStorage.setItem(KEY, savedAs(state));
      await useWorkspace.persist.rehydrate();
      expect(useWorkspace.getState().popped).toEqual({});
    });

    it('a panel window never writes the stored layout', () => {
      window.history.replaceState(null, '', '/sessions/ses-1/panel/terminals');
      writes = [];
      useWorkspace.getState().popOut('ses-1', 'chat');
      useWorkspace.getState().reset();
      useWorkspace.getState().applyKind('code');
      expect(writes).toEqual([]);
    });

    it('treats a panel window address the way the router does', () => {
      for (const path of ['/Sessions/ses-1/Panel/chat', '/sessions/ses-1/panel/chat/', '/SESSIONS/x/PANEL/terminals']) {
        window.history.replaceState(null, '', path);
        expect(isPanelWindow()).toBe(true);
      }
      for (const path of ['/sessions/ses-1', '/sessions/ses-1/panel', '/sessions/ses-1/panel/chat/extra']) {
        window.history.replaceState(null, '', path);
        expect(isPanelWindow()).toBe(false);
      }
      window.history.replaceState(null, '', '/Sessions/ses-1/Panel/chat');
      writes = [];
      useWorkspace.getState().reset();
      expect(writes).toEqual([]);
    });

    it('a panel window does not adopt layouts saved by other tabs', () => {
      window.history.replaceState(null, '', '/sessions/ses-1/panel/terminals');
      const next = saved();
      const id = tileWith('proxy');
      next.tiles[id] = { ...next.tiles[id]!, active: 'listeners' };
      otherTabSaves(next);
      expect(useWorkspace.getState().tiles[id]!.active).not.toBe('listeners');
    });

    it('loads a layout saved before popped panels existed with every group', async () => {
      const feed = 'network-0-1';
      const chat = 'network-2-0';
      const plan = 'tile-plan';
      const layout = {
        type: 'split',
        direction: 'row',
        children: [feed, { type: 'split', direction: 'row', children: [chat, plan], splitPercentages: [50, 50] }],
        splitPercentages: [22, 78],
      };
      const tiles = {
        [feed]: { panels: ['feed'], active: 'feed' },
        [chat]: { panels: ['chat', 'interceptions', 'findings'], active: 'chat' },
        [plan]: { panels: ['plan', 'terminals'], active: 'plan' },
      };
      localStorage.setItem(KEY, savedAs({ kind: 'network', layout, tiles, maximized: plan }));
      await useWorkspace.persist.rehydrate();
      const s = useWorkspace.getState();
      expect(s.layout).toEqual(layout);
      expect(s.tiles).toEqual(tiles);
      s.popOut('ses-1', 'terminals');
      s.dock('terminals');
      s.dockAway('ses-1');
      s.applyKind('network');
      expect(getLeaves(useWorkspace.getState().layout)).toEqual([feed, chat, plan]);
    });
  });
});

describe('useWorkspace across tabs', () => {
  const KEY = 'redcell.workspace.v8';

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function snapshot() {
    const { kind, layout, tiles } = useWorkspace.getState();
    return structuredClone({ kind, layout, tiles });
  }

  function stored() {
    return JSON.parse(localStorage.getItem(KEY)!).state.saved['ses-1'] as ReturnType<typeof snapshot>;
  }

  function otherTabSaves(state: ReturnType<typeof snapshot>) {
    const value = savedAs(state);
    localStorage.setItem(KEY, value);
    window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: value, storageArea: localStorage }));
  }

  function withoutPanel(state: ReturnType<typeof snapshot>, panel: string) {
    const id = Object.keys(state.tiles).find((k) => state.tiles[k]!.panels.includes(panel as never))!;
    const tile = state.tiles[id]!;
    const panels = tile.panels.filter((p) => p !== panel);
    state.tiles[id] = { panels, active: panels[0]! };
    return state;
  }

  it('adopts a layout saved by another tab', () => {
    otherTabSaves(withoutPanel(snapshot(), 'proxy'));
    expect(usedPanels(useWorkspace.getState().tiles).has('proxy')).toBe(false);
  });

  it('does not write back after adopting another tab layout', () => {
    const next = withoutPanel(snapshot(), 'proxy');
    const value = savedAs(next);
    localStorage.setItem(KEY, value);
    const spy = vi.spyOn(Storage.prototype, 'setItem');
    window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: value, storageArea: localStorage }));
    const id = tileWith('agents');
    useWorkspace.getState().setActive(id, 'agents');
    expect(spy).not.toHaveBeenCalled();
  });

  it('does not write when an action changes nothing', () => {
    useWorkspace.getState().addPanelAsTile('reports');
    const spy = vi.spyOn(Storage.prototype, 'setItem');
    useWorkspace.getState().addPanelAsTile('findings');
    useWorkspace.getState().setActive(tileWith('agents'), 'agents');
    useWorkspace.getState().closeTab(tileWith('agents'), 'agents');
    expect(spy).not.toHaveBeenCalled();
  });

  it('keeps a group closed in another tab when this tab changes layout state', () => {
    otherTabSaves(withoutPanel(snapshot(), 'proxy'));
    const id = tileWith('loot');
    useWorkspace.getState().setActive(id, 'loot');
    const saved = stored();
    expect(usedPanels(saved.tiles).has('proxy')).toBe(false);
    expect(saved.tiles[id]!.active).toBe('loot');
  });

  it('never persists the maximized group', () => {
    const id = tileWith('chat');
    useWorkspace.getState().toggleMaximize(id);
    useWorkspace.getState().setActive(tileWith('loot'), 'proxy');
    expect(stored()).not.toHaveProperty('maximized');
    expect(useWorkspace.getState().maximized).toBe(id);
  });

  it('does not write back after adopting another tab layout while maximized', () => {
    useWorkspace.getState().toggleMaximize(tileWith('chat'));
    const next = withoutPanel(snapshot(), 'proxy');
    const value = savedAs(next);
    localStorage.setItem(KEY, value);
    const spy = vi.spyOn(Storage.prototype, 'setItem');
    window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: value, storageArea: localStorage }));
    expect(spy).not.toHaveBeenCalled();
  });

  it('keeps this tab maximized when another tab keeps the group', () => {
    const id = tileWith('chat');
    useWorkspace.getState().toggleMaximize(id);
    otherTabSaves(withoutPanel(snapshot(), 'proxy'));
    expect(useWorkspace.getState().maximized).toBe(id);
  });

  it('ignores a maximize saved by another tab', () => {
    const other = { ...snapshot(), maximized: tileWith('chat') };
    otherTabSaves(withoutPanel(other, 'proxy'));
    expect(useWorkspace.getState().maximized).toBeNull();
  });

  it('clears maximize when another tab closes the maximized group', () => {
    const id = tileWith('chat');
    useWorkspace.getState().toggleMaximize(id);
    const next = snapshot();
    const keep = tileWith('agents');
    next.layout = keep;
    next.tiles = { [keep]: next.tiles[keep]! };
    otherTabSaves(next);
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(Object.keys(useWorkspace.getState().tiles)).toEqual([keep]);
  });

  it('ignores a layout saved by a tab showing another session', () => {
    const before = useWorkspace.getState();
    const other = { ...withoutPanel(snapshot(), 'proxy'), kind: 'code', at: 1 };
    const state = { saved: { ...before.saved, 'ses-2': other }, carried: null };
    const value = JSON.stringify({ state, version: 1 });
    localStorage.setItem(KEY, value);
    window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: value, storageArea: localStorage }));
    expect(useWorkspace.getState().kind).toBe('network');
    expect(usedPanels(useWorkspace.getState().tiles).has('proxy')).toBe(true);
    expect(useWorkspace.getState().saved['ses-2']!.kind).toBe('code');
  });
});

describe('default layout', () => {
  const KINDS = Object.keys(KIND_LAYOUTS).filter((kind) => kind !== 'planning');

  function expectChatBesideActivity() {
    const { layout, tiles } = useWorkspace.getState();
    expect(layout).toMatchObject({ type: 'split', direction: 'row', splitPercentages: [50, 50] });
    const [chat, rest, ...others] = getLeaves(layout).map((id) => tiles[id]!);
    expect(others).toEqual([]);
    expect(chat).toEqual({ panels: ['chat'], active: 'chat' });
    expect(rest!.active).toBe('feed');
    expect(rest!.panels[0]).toBe('feed');
    expect(rest!.panels.length).toBeGreaterThan(1);
    expect(new Set(rest!.panels).size).toBe(rest!.panels.length);
  }

  it.each(KINDS)('puts the chat beside one group led by Activity for %s sessions', (kind) => {
    useWorkspace.getState().freshLayout(kind);
    expectChatBesideActivity();
    useWorkspace.getState().addPanelAsTile('plan');
    useWorkspace.getState().reset();
    expectChatBesideActivity();
    useWorkspace.getState().freshLayout('planning');
    useWorkspace.getState().applyKind(kind);
    expectChatBesideActivity();
  });

  it('keeps the panels of each kind as tabs', () => {
    const panels = (kind: string) => {
      useWorkspace.getState().freshLayout(kind);
      return [...usedPanels(useWorkspace.getState().tiles)];
    };
    expect(panels('mobile')).toContain('device');
    expect(panels('osint')).toContain('intel');
    expect(panels('code')).toEqual(expect.arrayContaining(['files', 'reports']));
    expect(panels('code')).not.toContain('proxy');
    expect(panels('network')).toEqual(expect.arrayContaining(['proxy', 'browser', 'loot']));
  });
});

describe('planning layout', () => {
  it('opens a planning session with only the chat, then keeps that layout when the run starts', () => {
    const ws = useWorkspace.getState();
    ws.freshLayout('planning');
    expect([...usedPanels(useWorkspace.getState().tiles)]).toEqual(['chat']);
    useWorkspace.getState().adoptKind('network');
    expect(useWorkspace.getState().kind).toBe('network');
    expect([...usedPanels(useWorkspace.getState().tiles)]).toEqual(['chat']);
    useWorkspace.getState().revealPanel('feed');
    expect([...usedPanels(useWorkspace.getState().tiles)].sort()).toEqual(['chat', 'feed']);
  });

  it('freshLayout resets even when the kind is unchanged', () => {
    useWorkspace.getState().freshLayout('planning');
    useWorkspace.getState().revealPanel('settings');
    useWorkspace.getState().freshLayout('planning');
    expect([...usedPanels(useWorkspace.getState().tiles)]).toEqual(['chat']);
  });

  it('offers the planning panels while planning and the kind panels afterwards', () => {
    expect(panelsFor({ kind: 'network', status: 'planning' })).toEqual(['chat', 'settings', 'feed', 'files']);
    expect(panelsFor({ kind: 'code', status: 'active' })).toContain('settings');
    expect(panelsFor(undefined)).toBeNull();
  });
});
