import { useMutationState, type QueryClient } from '@tanstack/react-query';
import { create } from 'zustand';
import type { Run } from '@redcell/api-client';

export const STOP_RUN_KEY = ['stop-run'];
export const STOP_CHANNEL = 'redcell.stopping-runs';

export interface StopMessage {
  from: string;
  attempt: string;
  id: string;
  pending: boolean;
  run?: Run;
}

export interface StopQuestion {
  from: string;
  asking: true;
}

const randomId = () => Math.random().toString(36).slice(2);
const WINDOW_ID = randomId();

interface StopElsewhere {
  attempt: string;
  id: string;
}

const useStopsElsewhere = create<{ stops: StopElsewhere[] }>(() => ({ stops: [] }));

export function announceStop(id: string): (run?: Run) => void {
  if (typeof BroadcastChannel === 'undefined') return () => undefined;
  const channel = new BroadcastChannel(STOP_CHANNEL);
  const attempt = randomId();
  const tell = (pending: boolean, run?: Run) =>
    channel.postMessage({ from: WINDOW_ID, attempt, id, pending, run } satisfies StopMessage);
  let ended = false;
  const end = (run?: Run) => {
    if (ended) return;
    ended = true;
    window.removeEventListener('pagehide', onHide);
    tell(false, run);
    channel.close();
  };
  const onHide = () => end();
  window.addEventListener('pagehide', onHide);
  channel.onmessage = (e: MessageEvent) => {
    if ('asking' in (e.data as StopMessage | StopQuestion)) tell(true);
  };
  tell(true);
  return end;
}

export async function showStopped(qc: QueryClient, run: Run): Promise<void> {
  qc.setQueryData(['run', run.id], run);
  await Promise.all([
    qc.invalidateQueries({ queryKey: ['run', run.id] }),
    qc.invalidateQueries({ queryKey: ['runs', run.sessionId] }),
  ]);
}

export function followStops(qc: QueryClient): () => void {
  if (typeof BroadcastChannel === 'undefined') return () => undefined;
  const without = (attempt: string) => useStopsElsewhere.getState().stops.filter((s) => s.attempt !== attempt);
  const channel = new BroadcastChannel(STOP_CHANNEL);
  channel.onmessage = async (e: MessageEvent) => {
    const message = e.data as StopMessage | StopQuestion;
    if ('asking' in message || message.from === WINDOW_ID) return;
    const { attempt, id, pending, run } = message;
    if (pending) {
      useStopsElsewhere.setState({ stops: [...without(attempt), { attempt, id }] });
      return;
    }
    if (run) await showStopped(qc, run);
    useStopsElsewhere.setState({ stops: without(attempt) });
  };
  channel.postMessage({ from: WINDOW_ID, asking: true } satisfies StopQuestion);
  return () => {
    channel.close();
    useStopsElsewhere.setState({ stops: [] });
  };
}

export function useStoppingRuns(): string[] {
  const here = useMutationState({
    filters: { mutationKey: STOP_RUN_KEY, status: 'pending' },
    select: (m) => m.state.variables as string,
  });
  const elsewhere = useStopsElsewhere((s) => s.stops);
  return [...new Set([...here, ...elsewhere.map((s) => s.id)])];
}
