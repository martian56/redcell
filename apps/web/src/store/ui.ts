import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type Selection = { type: 'finding'; id: string } | { type: 'agent'; id: string } | null;

// Active session/run come from the URL; only the selection and preferences are persisted.
interface UIState {
  activeSessionId: string | null;
  setActiveSession: (id: string | null) => void;
  activeRunId: string | null;
  setActiveRun: (id: string | null) => void;
  runReveal: { runId: string; n: number } | null;
  revealRun: (runId: string) => void;
  questionFocus: { messageId: string; n: number } | null;
  focusQuestion: (messageId: string) => void;
  selection: Selection;
  select: (s: Selection) => void;
  autoOpenPanels: boolean;
  setAutoOpenPanels: (on: boolean) => void;
}

export const useUI = create<UIState>()(
  persist(
    (set) => ({
      activeSessionId: null,
      setActiveSession: (activeSessionId) => set({ activeSessionId }),
      activeRunId: null,
      setActiveRun: (activeRunId) => set({ activeRunId }),
      runReveal: null,
      revealRun: (runId) => set((s) => ({ runReveal: { runId, n: (s.runReveal?.n ?? 0) + 1 } })),
      questionFocus: null,
      focusQuestion: (messageId) =>
        set((s) => ({ questionFocus: { messageId, n: (s.questionFocus?.n ?? 0) + 1 } })),
      selection: null,
      select: (selection) => set({ selection }),
      autoOpenPanels: true,
      setAutoOpenPanels: (autoOpenPanels) => set({ autoOpenPanels }),
    }),
    {
      name: 'redcell.ui',
      partialize: (s) => ({ selection: s.selection, autoOpenPanels: s.autoOpenPanels }),
    },
  ),
);
