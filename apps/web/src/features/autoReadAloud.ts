import { useEffect, useRef } from 'react';
import type { ChatMessage } from '@redcell/api-client';
import { useApi } from '@/lib/api';
import { useHelpers, useRun, useRuns } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { useReadAloud } from '@/store/readAloud';
import { chatRunIdOf } from '@/app/useConsoleRun';

const MAX_HELD = 5;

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
  const listening = autoRead && !!chatRunId;
  const { data: helpers } = useHelpers(chatRunId, { enabled: listening });
  const available = helpers ? !!helpers.find((h) => h.task === 'speak')?.available : undefined;

  const availableRef = useRef(available);
  const held = useRef<ChatMessage[]>([]);

  useEffect(() => {
    availableRef.current = available;
    if (available === undefined) return;
    const waiting = held.current;
    held.current = [];
    if (!available) return;
    const player = useReadAloud.getState();
    waiting.forEach((m) => player.enqueue({ id: m.id, auto: true, load: () => api.chat.speech(m.id) }));
  }, [api, available]);

  useEffect(() => {
    if (!listening || !chatRunId) return;
    const seen = new Set<string>();
    held.current = [];
    const unsub = api.chat.subscribe(chatRunId, (m) => {
      if (seen.has(m.id)) return;
      seen.add(m.id);
      const player = useReadAloud.getState();
      if (m.role === 'operator') {
        held.current = [];
        player.stop();
        return;
      }
      if (!readsAloud(m)) return;
      if (availableRef.current === undefined) {
        held.current = [...held.current, m].slice(-MAX_HELD);
        return;
      }
      if (!availableRef.current) return;
      player.enqueue({ id: m.id, auto: true, load: () => api.chat.speech(m.id) });
    });
    const unwatch = useReadAloud.subscribe((now, before) => {
      if (now.cancelled !== before.cancelled) held.current = [];
    });
    return () => {
      held.current = [];
      unwatch();
      unsub();
    };
  }, [api, chatRunId, listening]);

  const priming = listening && available !== false;
  useEffect(() => {
    if (!priming) return;
    const prime = () => useReadAloud.getState().prime();
    window.addEventListener('pointerdown', prime, { capture: true, once: true });
    return () => window.removeEventListener('pointerdown', prime, { capture: true });
  }, [priming]);
}
