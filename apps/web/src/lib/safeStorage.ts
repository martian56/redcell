import type { StateStorage } from 'zustand/middleware';

export function safeStorage(get: () => Storage): StateStorage {
  return {
    getItem: (name) => {
      try {
        return get().getItem(name);
      } catch {
        return null;
      }
    },
    setItem: (name, value) => {
      try {
        get().setItem(name, value);
      } catch {
        return;
      }
    },
    removeItem: (name) => {
      try {
        get().removeItem(name);
      } catch {
        return;
      }
    },
  };
}
