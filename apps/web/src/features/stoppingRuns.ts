import { useMutationState, type QueryClient } from '@tanstack/react-query';
import { create } from 'zustand';
import type { Run } from '@redcell/api-client';

export const STOP_RUN_KEY = ['stop-run'];
export const STOP_CHANNEL = 'redcell.stopping-runs';

export interface StopMessage {
  from: string;
  id: string;
  pending: boolean;
  run?: Run;
}

const WINDOW_ID = Math.random().toString(36).slice(2);

const useStopsElsewhere = create<{ ids: string[] }>(() => ({ ids: [] }));

function tell(message: Omit<StopMessage, 'from'>) {
  if (typeof BroadcastChannel === 'undefined') return;
  const channel = new BroadcastChannel(STOP_CHANNEL);
  channel.postMessage({ from: WINDOW_ID, ...message } satisfies StopMessage);
  channel.close();
}

export function announceStop(id: string): (run?: Run) => void {
  const end = (run?: Run) => {
    window.removeEventListener('pagehide', onHide);
    tell({ id, pending: false, run });
  };
  const onHide = () => end();
  window.addEventListener('pagehide', onHide);
  tell({ id, pending: true });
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
  const without = (id: string) => useStopsElsewhere.getState().ids.filter((x) => x !== id);
  const channel = new BroadcastChannel(STOP_CHANNEL);
  channel.onmessage = async (e: MessageEvent) => {
    const { from, id, pending, run } = e.data as StopMessage;
    if (from === WINDOW_ID) return;
    if (pending) {
      useStopsElsewhere.setState({ ids: [...without(id), id] });
      return;
    }
    if (run) await showStopped(qc, run);
    useStopsElsewhere.setState({ ids: without(id) });
  };
  return () => {
    channel.close();
    useStopsElsewhere.setState({ ids: [] });
  };
}

export function useStoppingRuns(): string[] {
  const here = useMutationState({
    filters: { mutationKey: STOP_RUN_KEY, status: 'pending' },
    select: (m) => m.state.variables as string,
  });
  const elsewhere = useStopsElsewhere((s) => s.ids);
  return [...new Set([...here, ...elsewhere])];
}
