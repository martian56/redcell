import { createJSONStorage, type PersistStorage } from 'zustand/middleware';

export function dedupedJSONStorage<S>(
  getStorage: () => Storage = () => window.localStorage,
): PersistStorage<S> | undefined {
  const known = new Map<string, string | null>();
  return createJSONStorage<S>(() => {
    const storage = getStorage();
    return {
      getItem: (name) => {
        const value = storage.getItem(name);
        known.set(name, value);
        return value;
      },
      setItem: (name, value) => {
        if (known.get(name) === value) return;
        storage.setItem(name, value);
        known.set(name, value);
      },
      removeItem: (name) => {
        known.delete(name);
        storage.removeItem(name);
      },
    };
  });
}

interface PersistedStore {
  persist: {
    getOptions: () => { name?: string };
    rehydrate: () => Promise<void> | void;
  };
}

interface SyncOptions {
  accept?: (state: unknown) => boolean;
  target?: EventTarget;
  storage?: () => Storage;
}

function persistedState(raw: string): { ok: boolean; state?: unknown } {
  try {
    const parsed = JSON.parse(raw) as { state?: unknown } | null;
    return { ok: true, state: parsed?.state };
  } catch {
    return { ok: false };
  }
}

export function syncAcrossTabs(store: PersistedStore, options: SyncOptions = {}): () => void {
  const target = options.target ?? (typeof window === 'undefined' ? undefined : window);
  if (!target) return () => {};
  const area = options.storage ?? (() => window.localStorage);
  const onStorage = (event: Event) => {
    const e = event as StorageEvent;
    const name = store.persist.getOptions().name;
    if (!name || e.key !== name || e.newValue == null) return;
    if (e.storageArea !== area()) return;
    if (options.accept) {
      const parsed = persistedState(e.newValue);
      if (!parsed.ok || !options.accept(parsed.state)) return;
    }
    void store.persist.rehydrate();
  };
  target.addEventListener('storage', onStorage);
  return () => target.removeEventListener('storage', onStorage);
}
