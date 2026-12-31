import { create } from 'zustand';

// Active terminal tab per session. Output/scrollback lives in the xterm
// instance (see panels/Terminal.tsx).
interface ShellsState {
  active: Record<string, string>;
  setActive: (sessionId: string, id: string | null) => void;
}

export const useShells = create<ShellsState>((set) => ({
  active: {},
  setActive: (sessionId, id) =>
    set((s) => {
      const active = { ...s.active };
      if (id) active[sessionId] = id;
      else delete active[sessionId];
      return { active };
    }),
}));
