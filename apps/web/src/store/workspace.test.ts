import { beforeEach, describe, expect, it } from 'vitest';
import { getLeaves } from 'react-mosaic-component';
import { useWorkspace, usedPanels } from './workspace';

beforeEach(() => {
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

    it('reset and applyKind clear it', () => {
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().reset();
      expect(useWorkspace.getState().maximized).toBeNull();
      useWorkspace.getState().toggleMaximize(tileWith('chat'));
      useWorkspace.getState().applyKind('code');
      expect(useWorkspace.getState().maximized).toBeNull();
    });
  });
});
