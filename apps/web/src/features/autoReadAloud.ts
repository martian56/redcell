import { useEffect } from 'react';
import type { ChatMessage } from '@redcell/api-client';
import { useApi } from '@/lib/api';
import { useHelpers, useRun, useRuns } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { useReadAloud } from '@/store/readAloud';
import { chatRunIdOf } from '@/app/useConsoleRun';

export function readsAloud(m: ChatMessage): boolean {
  return m.role === 'assistant' && !m.card && !!m.text.trim();
}

export function useAutoReadAloud() {
  const api = useApi();
  const sessionId = useUI((s) => s.activeSessionId);
  const runId = useUI((s) => s.activeRunId);
  const { data: runs } = useRuns(sessionId);
  const { data: run } = useRun(runId);
  const chatRunId = chatRunIdOf(runId, run, runs);
  const autoRead = useReadAloud((s) => s.autoRead);
  const { data: helpers } = useHelpers(chatRunId, { enabled: autoRead && !!chatRunId });
  const available = !!helpers?.find((h) => h.task === 'speak')?.available;
  const on = autoRead && available && !!chatRunId;

  useEffect(() => {
    if (!on || !chatRunId) return;
    const seen = new Set<string>();
    return api.chat.subscribe(chatRunId, (m) => {
      if (seen.has(m.id)) return;
      seen.add(m.id);
      const player = useReadAloud.getState();
      if (m.role === 'operator') {
        player.stop();
        return;
      }
      if (!readsAloud(m)) return;
      player.enqueue({ id: m.id, auto: true, load: () => api.chat.speech(m.id) });
    });
  }, [api, chatRunId, on]);

  useEffect(() => {
    if (!on) return;
    const prime = () => useReadAloud.getState().prime();
    window.addEventListener('pointerdown', prime, { capture: true, once: true });
    return () => window.removeEventListener('pointerdown', prime, { capture: true });
  }, [on]);
}
