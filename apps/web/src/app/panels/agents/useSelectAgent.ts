import { useCallback, useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';
import { useIsMobile } from '@/lib/useIsMobile';
import { writeUrlParams } from '@/lib/urlState';
import { RUN_PARAM } from '../../useConsoleRun';

export const AGENT_PARAM = 'agent';

export function useSelectAgent(): { selectedId: string | null; selectAgent: (id: string, runId?: string) => void } {
  const selection = useUI((s) => s.selection);
  const select = useUI((s) => s.select);
  const activeRunId = useUI((s) => s.activeRunId);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const location = useLocation();
  const navigate = useNavigate();
  const mobile = useIsMobile();
  const selectAgent = useCallback(
    (id: string, runId?: string) => {
      select({ type: 'agent', id });
      revealPanel('context');
      const otherRun = runId && runId !== activeRunId ? { [RUN_PARAM]: runId } : null;
      writeUrlParams(
        location,
        navigate,
        { [AGENT_PARAM]: id, ...otherRun, ...(mobile ? { tab: 'context' } : {}) },
        mobile || otherRun ? 'push' : 'replace',
      );
    },
    [select, revealPanel, location, navigate, mobile, activeRunId],
  );
  return { selectedId: selection?.type === 'agent' ? selection.id : null, selectAgent };
}

export function useWatchedAgentParam(ready: boolean) {
  const location = useLocation();
  const navigate = useNavigate();
  const selection = useUI((s) => s.selection);
  const select = useUI((s) => s.select);
  const runId = useUI((s) => s.activeRunId);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const watched = new URLSearchParams(location.search).get(AGENT_PARAM);
  const urlRun = new URLSearchParams(location.search).get(RUN_PARAM);
  const latest = useRef({ location, navigate });
  latest.current = { location, navigate };

  const clear = useCallback(() => {
    writeUrlParams(latest.current.location, latest.current.navigate, { [AGENT_PARAM]: null }, 'replace');
  }, []);

  useEffect(() => {
    if (!ready || !watched) return;
    select({ type: 'agent', id: watched });
    revealPanel('context');
  }, [ready, watched, select, revealPanel]);

  const cameWith = useRef<{ agent: string | null; run: string | null }>({ agent: null, run: null });
  useEffect(() => {
    if (cameWith.current.agent !== watched) cameWith.current = { agent: watched, run: urlRun };
  }, [watched, urlRun]);

  const before = useRef(selection);
  useEffect(() => {
    if (before.current !== selection && selection?.type !== 'agent') clear();
    before.current = selection;
  }, [selection, clear]);

  const lastRun = useRef(runId);
  useEffect(() => {
    if (lastRun.current && runId && lastRun.current !== runId && cameWith.current.run !== runId) clear();
    lastRun.current = runId;
  }, [runId, clear]);
}
