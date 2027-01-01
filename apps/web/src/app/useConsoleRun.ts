import { useCallback, useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { Run, RunStatus, Session } from '@redcell/api-client';
import { useRuns, useSetActiveRun } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { toast } from '@/components/ui/toast';
import { errorStatus } from '@/lib/errors';
import { requestLeave } from '@/lib/leaveGuard';
import { useUrlState, writeUrlParams } from '@/lib/urlState';
import { APPROVE_PARAM, ASK_PARAM } from './useJumpToQuestion';

export const RUN_PARAM = 'run';

export function sessionPath(sessionId: string): string {
  return `/sessions/${encodeURIComponent(sessionId)}`;
}

export function runPath(sessionId: string, runId: string): string {
  return `${sessionPath(sessionId)}?${RUN_PARAM}=${encodeURIComponent(runId)}`;
}

export const LIVE_RUN_STATUSES: ReadonlySet<RunStatus> = new Set<RunStatus>(['queued', 'running', 'paused']);

export function liveRunOf(runs: Run[] | undefined): Run | null {
  return runs?.find((r) => LIVE_RUN_STATUSES.has(r.status)) ?? null;
}

export function chatRunIdOf(runId: string | null, run: Run | undefined, runs: Run[] | undefined): string | null {
  const live = liveRunOf(runs);
  return live && live.id !== runId && run?.kind !== 'planning' ? live.id : runId;
}

export function useOpenRun() {
  const location = useLocation();
  const navigate = useNavigate();
  const revealRun = useUI((s) => s.revealRun);
  return useCallback(
    (sessionId: string, runId: string, ask?: string | null, approve?: string | null) => {
      const base = sessionPath(sessionId);
      const extra: Record<string, string> = {};
      if (ask) extra[ASK_PARAM] = ask;
      if (approve) extra[APPROVE_PARAM] = approve;
      const hasExtra = Object.keys(extra).length > 0;
      if (location.pathname === base || location.pathname.startsWith(`${base}/`)) {
        if (new URLSearchParams(location.search).get(RUN_PARAM) === runId) {
          if (hasExtra) writeUrlParams(location, navigate, extra, 'replace');
          else revealRun(runId);
          return;
        }
        writeUrlParams(location, navigate, { [RUN_PARAM]: runId, ...extra }, 'push');
      } else {
        const suffix = new URLSearchParams(extra).toString();
        const to = suffix ? `${runPath(sessionId, runId)}&${suffix}` : runPath(sessionId, runId);
        requestLeave(to, () => navigate(to));
      }
    },
    [location, navigate, revealRun],
  );
}

const runCodec = {
  default: null as string | null,
  parse: (raw: string) => raw,
  serialize: (v: string | null) => v ?? '',
};

export function useConsoleRun(sessionId: string | null, session: Session | undefined, fetching: boolean) {
  const [urlRun, setUrlRun] = useUrlState<string | null>(RUN_PARAM, runCodec);
  const setUiRun = useUI((s) => s.setActiveRun);
  const { data: runs } = useRuns(sessionId);
  const { mutate: switchRun } = useSetActiveRun();
  const inflight = useRef<string | null>(null);
  const lastActive = useRef<{ id: string; run: string | null } | null>(null);
  const shown = useRef({ sessionId, urlRun });
  shown.current = { sessionId, urlRun };
  const runsFor = runs && runs.every((r) => r.sessionId === sessionId) ? runs : undefined;

  useEffect(() => {
    if (!session || session.id !== sessionId) return;
    const active = session.activeRunId ?? null;
    const prev = lastActive.current;
    lastActive.current = { id: session.id, run: active };
    const changed = prev !== null && prev.id === session.id && prev.run !== active;

    if (!urlRun) {
      setUiRun(active);
      if (active) setUrlRun(active, 'replace');
      return;
    }
    if (urlRun === active) {
      setUiRun(active);
      return;
    }
    if (changed) {
      setUiRun(active);
      setUrlRun(active, 'replace');
      return;
    }
    setUiRun(urlRun);
    if (!runsFor) return;
    const live = liveRunOf(runsFor);
    if (live && live.id !== urlRun) return;
    const key = `${session.id}:${urlRun}`;
    if (fetching || inflight.current === key) return;
    inflight.current = key;
    const stillShown = () => shown.current.sessionId === session.id && shown.current.urlRun === urlRun;
    switchRun(
      { sessionId: session.id, runId: urlRun },
      {
        onSettled: () => {
          if (inflight.current === key) inflight.current = null;
        },
        onError: (err) => {
          if (!stillShown() || errorStatus(err) === 409) return;
          toast('Could not switch to that run', 'error');
          setUiRun(active);
          setUrlRun(active, 'replace');
        },
      },
    );
  }, [session, sessionId, urlRun, fetching, runsFor, setUiRun, setUrlRun, switchRun]);
}
