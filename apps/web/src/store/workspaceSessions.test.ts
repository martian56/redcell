import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const KEY = 'redcell.workspace.v8';
const OLD_KEY = 'redcell.workspace.v7';

type Store = typeof import('./workspace');
let mod: Store;

const ws = () => mod.useWorkspace.getState();
const panels = () => [...mod.usedPanels(ws().tiles)];
const live = () => structuredClone({ kind: ws().kind, layout: ws().layout, tiles: ws().tiles });
const stored = () => JSON.parse(localStorage.getItem(KEY)!).state;

async function reload() {
  vi.resetModules();
  mod = await import('./workspace');
}

const oldLayout = {
  kind: 'network',
  layout: { type: 'split', direction: 'row', children: ['a', 'b'], splitPercentages: [35, 65] },
  tiles: {
    a: { panels: ['chat', 'plan'], active: 'plan' },
    b: { panels: ['feed', 'loot'], active: 'loot' },
  },
};

function saveOldLayout() {
  localStorage.setItem(OLD_KEY, JSON.stringify({ state: oldLayout, version: 0 }));
}

function visit(sessionId: string, kind = 'network') {
  ws().openSession(sessionId);
  if (ws().kind === 'planning') ws().adoptKind(kind);
}

beforeEach(async () => {
  localStorage.clear();
  await reload();
});

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
  localStorage.clear();
});

describe('a layout per session', () => {
  it('starts a session with no saved layout with only the chat panel', () => {
    visit('a');
    ws().revealPanel('feed');
    ws().openSession('b');
    expect(panels()).toEqual(['chat']);
    ws().adoptKind('code');
    expect(ws().kind).toBe('code');
    expect(panels()).toEqual(['chat']);
  });

  it('keeps separate layouts for two sessions', () => {
    visit('a');
    ws().revealPanel('findings');
    ws().addTab(Object.keys(ws().tiles)[0]!, 'plan');
    const a = live();
    visit('b', 'code');
    ws().revealPanel('files');
    const b = live();
    ws().openSession('a');
    expect(live()).toEqual(a);
    ws().openSession('b');
    expect(live()).toEqual(b);
    expect(b).not.toEqual(a);
  });

  it('does not write one session layout into another while switching', () => {
    visit('a');
    ws().revealPanel('findings');
    const a = live();
    const seen: string[] = [];
    const stop = mod.useWorkspace.subscribe((s) => {
      if (s.sessionId === 'b') seen.push(JSON.stringify(s.saved.b!.tiles), JSON.stringify(s.tiles));
    });
    ws().openSession('b');
    stop();
    expect(seen.length).toBeGreaterThan(0);
    for (const tiles of seen) expect(tiles).not.toContain('findings');
    ws().reset();
    expect(stored().saved.a).toMatchObject(a);
  });

  it('changes nothing in a session after it was left', () => {
    visit('a');
    const a = live();
    ws().openSession(null);
    ws().freshLayout('code');
    ws().openSession('a');
    expect(live()).toEqual(a);
  });

  it('brings every layout back after a reload', async () => {
    visit('a');
    ws().revealPanel('findings');
    const a = live();
    visit('b');
    ws().revealPanel('loot');
    const b = live();
    await reload();
    ws().openSession('b');
    expect(live()).toEqual(b);
    ws().openSession('a');
    expect(live()).toEqual(a);
  });

  it('restores a maximized group when the session changes', () => {
    visit('a');
    ws().toggleMaximize(Object.keys(ws().tiles)[0]!);
    ws().openSession('b');
    expect(ws().maximized).toBeNull();
    ws().openSession('a');
    expect(ws().maximized).toBeNull();
  });

  it('keeps thirty sessions and drops the one used longest ago', () => {
    for (let i = 0; i < 30; i++) ws().openSession(`s${i}`);
    ws().openSession('s0');
    ws().openSession('s30');
    const kept = Object.keys(stored().saved);
    expect(kept).toHaveLength(30);
    expect(kept).toContain('s0');
    expect(kept).toContain('s30');
    expect(kept).not.toContain('s1');
  });

  it.each([
    ['is saved again when it is still edited', false],
    ['stays gone when it was deleted as well', true],
  ])('a session dropped for age %s', async (_, deleted) => {
    visit('a');
    const tabA = mod;
    await reload();
    for (let i = 0; i < 30; i++) ws().openSession(`s${i}`);
    expect(stored().saved.a).toBeUndefined();
    if (deleted) ws().forgetSession('a');
    mod = tabA;
    ws().revealPanel('findings');
    const edited = live();
    await reload();
    ws().openSession('a');
    expect(panels().includes('findings')).toBe(!deleted);
    if (!deleted) expect(live()).toEqual(edited);
    expect(Object.keys(stored().saved)).toHaveLength(30);
  });

  it('forgets the layout of a deleted session', () => {
    visit('a');
    visit('b');
    ws().forgetSession('a');
    expect(Object.keys(stored().saved)).toEqual(['b']);
  });

  it.each(['constructor', 'toString', '__proto__'])('treats %s as an ordinary session id', async (id) => {
    ws().forgetSession(id);
    ws().openSession(id);
    expect(ws().kind).toBe('planning');
    expect(panels()).toEqual(['chat']);
    ws().adoptKind('network');
    ws().revealPanel('findings');
    const saved = live();
    await reload();
    ws().openSession(id);
    expect(live()).toEqual(saved);
    ws().forgetSession(id);
    expect(Object.keys(stored().saved)).toEqual([]);
  });

  it('gives the layout of an earlier version to a session named like a built-in property', async () => {
    saveOldLayout();
    await reload();
    ws().openSession('constructor');
    expect(live()).toEqual(oldLayout);
    expect(ws().carried).toBeNull();
  });

  it('ignores a damaged saved layout', async () => {
    visit('a');
    const state = stored();
    state.saved.a.tiles = {};
    localStorage.setItem(KEY, JSON.stringify({ state, version: 1 }));
    await reload();
    ws().openSession('a');
    expect(panels()).toEqual(['chat']);
  });
});

describe('the single layout saved by earlier versions', () => {
  it('goes to the next session opened and to no other', async () => {
    saveOldLayout();
    await reload();
    ws().openSession('a');
    expect(live()).toEqual(oldLayout);
    ws().openSession('b');
    expect(panels()).toEqual(['chat']);
    await reload();
    ws().openSession('a');
    expect(live()).toEqual(oldLayout);
    ws().openSession('c');
    expect(panels()).toEqual(['chat']);
  });

  it('waits across reloads until a session is opened', async () => {
    saveOldLayout();
    await reload();
    await reload();
    ws().openSession('a');
    expect(live()).toEqual(oldLayout);
  });
});

describe('session layouts across windows and tabs', () => {
  function otherTabSaves(change: (state: ReturnType<typeof stored>) => void) {
    const state = stored();
    change(state);
    const value = JSON.stringify({ state, version: 1 });
    localStorage.setItem(KEY, value);
    window.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: value, storageArea: localStorage }));
  }

  it('never writes from a panel window, not even to migrate', async () => {
    visit('a');
    const before = localStorage.getItem(KEY);
    window.history.replaceState(null, '', '/sessions/a/panel/chat');
    ws().openSession('b');
    ws().freshLayout('code');
    ws().forgetSession('a');
    expect(localStorage.getItem(KEY)).toBe(before);
    localStorage.clear();
    saveOldLayout();
    await reload();
    ws().openSession('a');
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it('docks a window of another session without adding its panel here', () => {
    visit('a');
    ws().popOut('a', 'loot');
    ws().openSession('b');
    const { layout, tiles } = ws();
    ws().dock('loot');
    expect(ws().popped).toEqual({});
    expect(ws().layout).toBe(layout);
    expect(ws().tiles).toBe(tiles);
  });

  it('docks a window into the session it came from', () => {
    visit('a');
    ws().popOut('a', 'loot');
    ws().dock('loot');
    ws().openSession('b');
    expect(panels()).not.toContain('loot');
    ws().openSession('a');
    expect(panels()).toContain('loot');
  });

  it('does not save a session again after another tab deleted it', () => {
    visit('a');
    otherTabSaves((state) => {
      delete state.saved.a;
    });
    ws().revealPanel('findings');
    expect(panels()).toEqual(['chat', 'findings']);
    expect(stored().saved).toEqual({});
  });

  describe('before this tab hears about a change', () => {
    function savedUnheard(change: (state: ReturnType<typeof stored>) => void) {
      const state = stored();
      change(state);
      localStorage.setItem(KEY, JSON.stringify({ state, version: 1 }));
    }

    it('keeps what another tab saved for the same session', () => {
      visit('a');
      ws().revealPanel('findings');
      savedUnheard((state) => {
        state.saved.a = { ...oldLayout, at: state.saved.a.at };
      });
      ws().revealPanel('settings');
      expect(panels()).toEqual(['chat', 'plan', 'feed', 'loot', 'settings']);
      expect(stored().saved.a).toMatchObject(live());
    });

    it('keeps what another tab saved for its own session', () => {
      visit('a');
      visit('b');
      savedUnheard((state) => {
        state.saved.a = { ...oldLayout, at: state.saved.a.at };
      });
      ws().revealPanel('findings');
      expect(stored().saved.a).toMatchObject(oldLayout);
      expect(stored().saved.b).toMatchObject(live());
    });

    it('keeps it when a panel is only moved to a window', () => {
      visit('a');
      visit('b');
      savedUnheard((state) => {
        state.saved.a = { ...oldLayout, at: state.saved.a.at };
      });
      ws().popOut('b', 'chat');
      expect(stored().saved.a).toMatchObject(oldLayout);
    });

    it('does not bring back sessions another tab deleted', () => {
      visit('a');
      visit('b');
      savedUnheard((state) => {
        state.saved = {};
      });
      ws().revealPanel('findings');
      expect(stored().saved).toEqual({});
    });

    it('gives the layout of an earlier version to one session only', async () => {
      saveOldLayout();
      await reload();
      savedUnheard((state) => {
        state.saved.a = { ...state.carried, at: 1 };
        state.carried = null;
      });
      ws().openSession('b');
      expect(panels()).toEqual(['chat']);
      expect(stored().saved.a).toMatchObject(oldLayout);
    });

    it('preserves live edits after a failed localStorage save when storage recovers', () => {
      visit('a');
      const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementationOnce(() => {
        throw new Error('quota exceeded');
      });
      expect(() => ws().revealPanel('findings')).toThrow('quota exceeded');
      setItem.mockRestore();
      ws().revealPanel('settings');
      expect(panels()).toEqual(['chat', 'findings', 'settings']);
      expect(stored().saved.a.tiles).toEqual(ws().tiles);
    });

    it('ignores a stale layout tree resize after another tab resets the session', async () => {
      visit('a');
      ws().revealPanel('findings');
      const staleLayout = ws().layout;
      const resetLayout = {
        type: 'split' as const,
        direction: 'row' as const,
        children: ['reset-a', 'reset-b'] as [string, string],
        splitPercentages: [50, 50] as [number, number],
      };
      const resetTiles = {
        'reset-a': { panels: ['chat' as const], active: 'chat' as const },
        'reset-b': { panels: ['plan' as const], active: 'plan' as const },
      };
      savedUnheard((state) => {
        state.saved.a = { kind: 'network', layout: resetLayout, tiles: resetTiles, at: state.saved.a.at + 1 };
      });
      ws().setLayout(staleLayout);
      expect(ws().layout).toEqual(resetLayout);
      expect(ws().tiles).toEqual(resetTiles);
      await reload();
      ws().openSession('a');
      expect(panels()).toEqual(['chat', 'plan']);
    });
  });

  it('keeps the layout another tab saved for another session', () => {
    visit('a');
    visit('b');
    const b = live();
    otherTabSaves((state) => {
      state.saved.a = { ...oldLayout, at: state.saved.a.at };
    });
    expect(live()).toEqual(b);
    ws().revealPanel('feed');
    expect(stored().saved.a).toMatchObject(oldLayout);
    ws().openSession('a');
    expect(live()).toEqual(oldLayout);
  });
});
