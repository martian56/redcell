import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import { safeStorage } from '@/lib/safeStorage';

interface ChatDraftState {
  drafts: Record<string, string>;
  setDraft: (key: string, text: string) => void;
}

export const useChatDrafts = create<ChatDraftState>()(
  persist(
    (set) => ({
      drafts: {},
      setDraft: (key, text) =>
        set((s) => {
          if ((s.drafts[key] ?? '') === text) return s;
          const drafts = { ...s.drafts };
          if (text) drafts[key] = text;
          else delete drafts[key];
          return { drafts };
        }),
    }),
    { name: 'redcell.chat-drafts', storage: createJSONStorage(() => safeStorage(() => sessionStorage)) },
  ),
);

export function readDraft(key: string): string {
  return useChatDrafts.getState().drafts[key] ?? '';
}
