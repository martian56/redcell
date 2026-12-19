import { useCallback, useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { Session } from '@redcell/api-client';
import { useSetActiveRun } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { toast } from '@/components/ui/toast';
import { runConflictMessage } from '@/lib/errors';
import { useUrlState, writeUrlParams } from '@/lib/urlState';

export const RUN_PARAM = 'run';

export function sessionPath(sessionId: string): string {
  return `/sessions/${encodeURIComponent(sessionId)}`;
}

export function runPath(sessionId: string, runId: string): string {
  return `${sessionPath(sessionId)}?${RUN_PARAM}=${encodeURIComponent(runId)}`;
}

export function useOpenRun() {
  const location = useLocation();
  const navigate = useNavigate();
  return useCallback(
    (sessionId: string, runId: string) => {
      const base = sessionPath(sessionId);
      if (location.pathname === base || location.pathname.startsWith(`${base}/`)) {
        writeUrlParams(location, navigate, { [RUN_PARAM]: runId }, 'push');
      } else {
        navigate(runPath(sessionId, runId));
      }
    },
    [location, navigate],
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
  const { mutate: switchRun } = useSetActiveRun();
  const inflight = useRef<string | null>(null);
  const lastActive = useRef<{ id: string; run: string | null } | null>(null);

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
    const key = `${session.id}:${urlRun}`;
    if (inflight.current === key) {
      setUiRun(urlRun);
      return;
    }
    if (changed) {
      setUiRun(active);
      setUrlRun(active, 'replace');
      return;
    }
    if (fetching) return;
    inflight.current = key;
    setUiRun(urlRun);
    switchRun(
      { sessionId: session.id, runId: urlRun },
      {
        onSettled: () => {
          if (inflight.current === key) inflight.current = null;
        },
        onError: (err) => {
          toast(runConflictMessage(err) ?? 'Could not switch to that run', 'error');
          setUiRun(active);
          setUrlRun(active, 'replace');
        },
      },
    );
  }, [session, sessionId, urlRun, fetching, setUiRun, setUrlRun, switchRun]);
}
