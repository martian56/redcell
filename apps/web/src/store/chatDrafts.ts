import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import { safeStorage } from '@/lib/safeStorage';

interface ChatDraftState {
  drafts: Record<string, string>;
  playbooks: Record<string, string[]>;
  priority: Record<string, boolean>;
  queueCollapsed: Record<string, boolean>;
  setDraft: (key: string, text: string) => void;
  setPlaybooks: (key: string, playbooks: string[]) => void;
  setPriority: (key: string, priority: boolean) => void;
  setQueueCollapsed: (key: string, collapsed: boolean) => void;
}

const NO_PLAYBOOKS: string[] = [];

function withEntry<T>(all: Record<string, T>, key: string, value: T | undefined): Record<string, T> {
  const next = { ...all };
  if (value === undefined) delete next[key];
  else next[key] = value;
  return next;
}

export const useChatDrafts = create<ChatDraftState>()(
  persist(
    (set) => ({
      drafts: {},
      playbooks: {},
      priority: {},
      queueCollapsed: {},
      setDraft: (key, text) =>
        set((s) => ((s.drafts[key] ?? '') === text ? s : { drafts: withEntry(s.drafts, key, text || undefined) })),
      setPlaybooks: (key, playbooks) =>
        set((s) => ({ playbooks: withEntry(s.playbooks, key, playbooks.length ? playbooks : undefined) })),
      setPriority: (key, priority) =>
        set((s) => ({ priority: withEntry(s.priority, key, priority || undefined) })),
      setQueueCollapsed: (key, collapsed) =>
        set((s) => ({ queueCollapsed: withEntry(s.queueCollapsed, key, collapsed || undefined) })),
    }),
    { name: 'redcell.chat-drafts', storage: createJSONStorage(() => safeStorage(() => sessionStorage)) },
  ),
);

export function readDraft(key: string): string {
  return useChatDrafts.getState().drafts[key] ?? '';
}

export function draftPlaybooks(s: Pick<ChatDraftState, 'playbooks'>, key: string): string[] {
  return s.playbooks[key] ?? NO_PLAYBOOKS;
}
