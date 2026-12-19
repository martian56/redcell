import { afterEach, describe, expect, it, vi } from 'vitest';
import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { dedupedJSONStorage, syncAcrossTabs } from './persistSync';

const KEY = 'redcell.persist-sync.test';

interface Notes {
  kind: string;
  items: string[];
  add: (item: string) => void;
  touch: () => void;
}

const cleanups: (() => void)[] = [];

afterEach(() => {
  while (cleanups.length) cleanups.pop()!();
  vi.restoreAllMocks();
});

function openTab(accept?: (state: unknown) => boolean) {
  const target = new EventTarget();
  const store = create<Notes>()(
    persist(
      (set) => ({
        kind: 'network',
        items: [],
        add: (item) => set((s) => ({ items: [...s.items, item] })),
        touch: () => set((s) => ({ items: [...s.items] })),
      }),
      { name: KEY, storage: dedupedJSONStorage() },
    ),
  );
  cleanups.push(syncAcrossTabs(store, { target, accept }));
  return { store, target };
}

function deliver(to: { target: EventTarget }) {
  to.target.dispatchEvent(
    new StorageEvent('storage', { key: KEY, newValue: localStorage.getItem(KEY), storageArea: localStorage }),
  );
}

describe('dedupedJSONStorage', () => {
  it('writes a real change', () => {
    const { store } = openTab();
    store.getState().add('a');
    expect(JSON.parse(localStorage.getItem(KEY)!).state.items).toEqual(['a']);
  });

  it('skips a write when the persisted state did not change', () => {
    const { store } = openTab();
    store.getState().add('a');
    const spy = vi.spyOn(Storage.prototype, 'setItem');
    store.getState().touch();
    expect(spy).not.toHaveBeenCalled();
  });
});

describe('syncAcrossTabs', () => {
  it('adopts a change saved by another tab', () => {
    const a = openTab();
    const b = openTab();
    a.store.getState().add('from-a');
    deliver(b);
    expect(b.store.getState().items).toEqual(['from-a']);
  });

  it('does not write back after adopting', () => {
    const a = openTab();
    const b = openTab();
    a.store.getState().add('from-a');
    const spy = vi.spyOn(Storage.prototype, 'setItem');
    deliver(b);
    b.store.getState().touch();
    expect(spy).not.toHaveBeenCalled();
  });

  it('keeps the other tab change when this tab makes its own', () => {
    const a = openTab();
    const b = openTab();
    a.store.getState().add('from-a');
    deliver(b);
    b.store.getState().add('from-b');
    deliver(a);
    expect(JSON.parse(localStorage.getItem(KEY)!).state.items).toEqual(['from-a', 'from-b']);
    expect(a.store.getState().items).toEqual(['from-a', 'from-b']);
  });

  it('ignores other keys, cleared storage and other storage areas', () => {
    const a = openTab();
    a.store.getState().add('mine');
    const send = (init: StorageEventInit) => a.target.dispatchEvent(new StorageEvent('storage', init));
    localStorage.setItem(KEY, JSON.stringify({ state: { kind: 'network', items: ['other'] }, version: 0 }));
    send({ key: 'something.else', newValue: '{}', storageArea: localStorage });
    send({ key: KEY, newValue: null, storageArea: localStorage });
    send({ key: null, newValue: null, storageArea: localStorage });
    send({ key: KEY, newValue: localStorage.getItem(KEY), storageArea: sessionStorage });
    expect(a.store.getState().items).toEqual(['mine']);
  });

  it('ignores a change the accept check rejects', () => {
    const a = openTab();
    const b = openTab((s) => (s as { kind?: string }).kind === 'network');
    localStorage.setItem(KEY, JSON.stringify({ state: { kind: 'code', items: ['code'] }, version: 0 }));
    deliver(b);
    expect(b.store.getState().items).toEqual([]);
    a.store.getState().add('net');
    deliver(b);
    expect(b.store.getState().items).toEqual(['net']);
  });

  it('writes over a rejected layout on the next harmless action', () => {
    const b = openTab((s) => (s as { kind?: string }).kind === 'network');
    b.store.getState().add('net');
    localStorage.setItem(KEY, JSON.stringify({ state: { kind: 'code', items: ['code'] }, version: 0 }));
    deliver(b);
    b.store.getState().touch();
    expect(JSON.parse(localStorage.getItem(KEY)!).state).toEqual({ kind: 'network', items: ['net'] });
  });

  it('judges the value in storage now, not the one in the event', () => {
    const b = openTab((s) => (s as { kind?: string }).kind === 'network');
    const stale = JSON.stringify({ state: { kind: 'network', items: ['net'] }, version: 0 });
    localStorage.setItem(KEY, JSON.stringify({ state: { kind: 'code', items: ['code'] }, version: 0 }));
    b.target.dispatchEvent(new StorageEvent('storage', { key: KEY, newValue: stale, storageArea: localStorage }));
    expect(b.store.getState().items).toEqual([]);
    expect(b.store.getState().kind).toBe('network');
  });

  it('stops listening after cleanup', () => {
    const a = openTab();
    const b = openTab();
    cleanups.pop()!();
    a.store.getState().add('late');
    deliver(b);
    expect(b.store.getState().items).toEqual([]);
  });
});
