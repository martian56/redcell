import { createJSONStorage, type PersistStorage } from 'zustand/middleware';

export function dedupedJSONStorage<S>(
  getStorage: () => Storage = () => window.localStorage,
): PersistStorage<S> | undefined {
  return createJSONStorage<S>(() => {
    const storage = getStorage();
    return {
      getItem: (name) => storage.getItem(name),
      setItem: (name, value) => {
        if (storage.getItem(name) === value) return;
        storage.setItem(name, value);
      },
      removeItem: (name) => storage.removeItem(name),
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
    const storage = area();
    if (e.storageArea !== storage) return;
    const current = storage.getItem(name);
    if (current == null) return;
    if (options.accept) {
      const parsed = persistedState(current);
      if (!parsed.ok || !options.accept(parsed.state)) return;
    }
    void store.persist.rehydrate();
  };
  target.addEventListener('storage', onStorage);
  return () => target.removeEventListener('storage', onStorage);
}
