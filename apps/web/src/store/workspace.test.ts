import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getLeaves } from 'react-mosaic-component';
import { useWorkspace, usedPanels } from './workspace';

beforeEach(() => {
  useWorkspace.setState({ popped: {} });
  useWorkspace.getState().applyKind('network');
  useWorkspace.getState().reset();
});

function tileWith(panel: string): string {
  const entry = Object.entries(useWorkspace.getState().tiles).find(([, t]) => t.panels.includes(panel as never));
  if (!entry) throw new Error(`no tile with ${panel}`);
  return entry[0];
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

    function tileOf(panel: string): string | undefined {
      return Object.entries(useWorkspace.getState().tiles).find(([, t]) => t.panels.includes(panel as never))?.[0];
    }

    it('removes the tab and remembers its group and position', () => {
      const id = tileWith('loot');
      const before = useWorkspace.getState().tiles[id]!.panels;
      const index = before.indexOf('loot');
      useWorkspace.getState().setActive(id, 'loot');
      useWorkspace.getState().popOut(SID, 'loot');
      const s = useWorkspace.getState();
      expect(tileOf('loot')).toBeUndefined();
      expect(s.tiles[id]!.panels).toEqual(before.filter((p) => p !== 'loot'));
      expect(s.tiles[id]!.active).toBe(before[index + 1]);
      expect(s.popped.loot).toEqual({ sessionId: SID, place: { tileId: id, index, split: null } });
    });

    it('docks back into the same group, position and makes it active', () => {
      const id = tileWith('loot');
      const before = [...useWorkspace.getState().tiles[id]!.panels];
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().dock('loot');
      const s = useWorkspace.getState();
      expect(s.tiles[id]!.panels).toEqual(before);
      expect(s.tiles[id]!.active).toBe('loot');
      expect(s.popped.loot).toBeUndefined();
    });

    it('popping out the only tab closes the group and docking restores the same split', () => {
      const id = tileWith('agents');
      const layout = useWorkspace.getState().layout;
      useWorkspace.getState().popOut(SID, 'agents');
      let s = useWorkspace.getState();
      expect(s.tiles[id]).toBeUndefined();
      expect(getLeaves(s.layout)).not.toContain(id);
      expect(s.popped.agents?.place?.split).not.toBeNull();
      useWorkspace.getState().dock('agents');
      s = useWorkspace.getState();
      expect(s.layout).toEqual(layout);
      expect(s.tiles[id]).toEqual({ panels: ['agents'], active: 'agents' });
    });

    it('docks as a new group when its old place is gone', () => {
      const id = tileWith('loot');
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().setLayout(tileWith('chat'));
      expect(useWorkspace.getState().tiles[id]).toBeUndefined();
      useWorkspace.getState().dock('loot');
      const s = useWorkspace.getState();
      const holder = tileOf('loot')!;
      expect(s.tiles[holder]).toEqual({ panels: ['loot'], active: 'loot' });
      expect(getLeaves(s.layout)).toEqual([tileWith('chat'), holder]);
    });

    it('popping out the last panel empties the layout and docking brings it back', () => {
      const chat = tileWith('chat');
      useWorkspace.getState().setLayout(chat);
      useWorkspace.getState().closeTab(chat, 'interceptions');
      useWorkspace.getState().popOut(SID, 'chat');
      expect(useWorkspace.getState().layout).toBeNull();
      useWorkspace.getState().dock('chat');
      const s = useWorkspace.getState();
      expect(getLeaves(s.layout)).toHaveLength(1);
      expect(usedPanels(s.tiles).has('chat')).toBe(true);
    });

    it('keeps adds and hints from duplicating a popped out panel', () => {
      useWorkspace.getState().popOut(SID, 'loot');
      const before = useWorkspace.getState();
      useWorkspace.getState().addPanelAsTile('loot');
      useWorkspace.getState().showPanel('loot');
      useWorkspace.getState().addTab(tileWith('chat'), 'loot');
      expect(useWorkspace.getState().tiles).toBe(before.tiles);
      expect(useWorkspace.getState().layout).toBe(before.layout);
    });

    it('popping out of a maximized group restores the layout', () => {
      const id = tileWith('loot');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().popOut(SID, 'loot');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('popping out of another group keeps the maximize', () => {
      const id = tileWith('chat');
      useWorkspace.getState().toggleMaximize(id);
      useWorkspace.getState().popOut(SID, 'loot');
      expect(useWorkspace.getState().maximized).toBe(id);
    });

    it('docking while another group is maximized restores so the panel is visible', () => {
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().dock('loot');
      expect(useWorkspace.getState().maximized).toBeNull();
    });

    it('records a panel that is not in the layout without touching it', () => {
      useWorkspace.getState().closeTab(tileWith('proxy'), 'proxy');
      const before = useWorkspace.getState().layout;
      useWorkspace.getState().popOut(SID, 'proxy');
      expect(useWorkspace.getState().popped.proxy).toEqual({ sessionId: SID, place: null });
      expect(useWorkspace.getState().layout).toBe(before);
    });

    it('dockAway docks only the panels of other sessions', () => {
      useWorkspace.getState().popOut(SID, 'loot');
      useWorkspace.getState().popOut('ses-2', 'chat');
      useWorkspace.getState().dockAway('ses-2');
      const s = useWorkspace.getState();
      expect(s.popped.loot).toBeUndefined();
      expect(usedPanels(s.tiles).has('loot')).toBe(true);
      expect(s.popped.chat?.sessionId).toBe('ses-2');
      expect(usedPanels(s.tiles).has('chat')).toBe(false);
    });

    it('reset keeps popped out panels out of the fresh layout', () => {
      useWorkspace.getState().popOut(SID, 'chat');
      useWorkspace.getState().reset();
      const s = useWorkspace.getState();
      expect(usedPanels(s.tiles).has('chat')).toBe(false);
      expect(s.popped.chat?.sessionId).toBe(SID);
      useWorkspace.getState().dock('chat');
      expect(usedPanels(useWorkspace.getState().tiles).has('chat')).toBe(true);
    });

    it('applyKind forgets popped out panels so the new layout is complete', () => {
      useWorkspace.getState().popOut(SID, 'chat');
      useWorkspace.getState().applyKind('code');
      const s = useWorkspace.getState();
      expect(s.popped).toEqual({});
      expect(usedPanels(s.tiles).has('chat')).toBe(true);
    });

    it('drops a stored flag on load when the panel is also in the stored layout', async () => {
      const { layout, tiles, kind } = useWorkspace.getState();
      localStorage.setItem(
        'redcell.workspace.v7',
        JSON.stringify({
          state: {
            kind,
            layout,
            tiles,
            maximized: null,
            popped: {
              chat: { sessionId: SID, place: null },
              bogus: { sessionId: SID, place: null },
              reports: { sessionId: SID, place: null },
            },
          },
          version: 0,
        }),
      );
      await useWorkspace.persist.rehydrate();
      expect(useWorkspace.getState().popped).toEqual({ reports: { sessionId: SID, place: null } });
      localStorage.removeItem('redcell.workspace.v7');
    });
  });
});

describe('useWorkspace across tabs', () => {
  const KEY = 'redcell.workspace.v7';

  afterEach(() => {
    vi.restoreAllMocks();
  });

  function snapshot() {
    const { kind, layout, tiles, popped } = useWorkspace.getState();
    return structuredClone({ kind, layout, tiles, popped });
  }

  function stored() {
    return JSON.parse(localStorage.getItem(KEY)!).state as ReturnType<typeof snapshot>;
  }

  function otherTabSaves(state: ReturnType<typeof snapshot>) {
    const value = JSON.stringify({ state, version: 0 });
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
    const value = JSON.stringify({ state: next, version: 0 });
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
    const value = JSON.stringify({ state: next, version: 0 });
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

  it('ignores a layout saved by a tab showing another kind of session', () => {
    const code = snapshot();
    code.kind = 'code';
    otherTabSaves(withoutPanel(code, 'proxy'));
    expect(useWorkspace.getState().kind).toBe('network');
    expect(usedPanels(useWorkspace.getState().tiles).has('proxy')).toBe(true);
  });
});
