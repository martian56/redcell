import { useEffect, useLayoutEffect, useRef } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { PLANNING_KIND, useWorkspace } from '@/store/workspace';
import { useSession } from '@/features/hooks';
import { usePanelHints } from '@/features/panelHints';
import { followStops } from '@/features/stoppingRuns';
import { useAutoReadAloud } from '@/features/autoReadAloud';
import { startPopoutHost } from '@/lib/popout';
import { queryClient } from '@/lib/query';
import { reapTerminals } from '@/lib/terminals';
import { Empty, Spinner } from '@/components/ui/primitives';
import { errorStatus } from '@/lib/errors';
import { Workspace } from './Workspace';
import { useConsoleRun } from './useConsoleRun';
import { useAskParam } from './useJumpToQuestion';
import { useMaximizedParam } from './useMaximizedParam';
import { useWatchedAgentParam } from './panels/agents/useSelectAgent';

export function ConsolePage() {
  const { id } = useParams();
  const setActiveSession = useUI((s) => s.setActiveSession);
  const openSession = useWorkspace((s) => s.openSession);
  const openedSession = useWorkspace((s) => s.sessionId);
  const applyKind = useWorkspace((s) => s.applyKind);
  const adoptKind = useWorkspace((s) => s.adoptKind);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const seen = useRef<{ id: string; status: string } | null>(null);
  const activeRunId = useUI((s) => s.activeRunId);
  const { data: session, error, isLoading, isFetching, isRefetchError } = useSession(id ?? null);
  useConsoleRun(id ?? null, session, isFetching);
  useAutoReadAloud();
  const workspaceKind = useWorkspace((s) => s.kind);
  const sessionKind = session?.status === 'planning' ? PLANNING_KIND : session?.kind;
  const settled = !!session && session.id === id && openedSession === id && workspaceKind === sessionKind;
  useWatchedAgentParam(settled);
  useMaximizedParam(session, settled);
  useAskParam(settled);
  usePanelHints(
    session?.id === id && session?.status !== 'planning' ? activeRunId : null,
    session?.status === 'planning' ? undefined : session?.kind,
  );

  useLayoutEffect(() => {
    openSession(id ?? null);
  }, [id, openSession]);

  useLayoutEffect(() => () => openSession(null), [openSession]);

  useEffect(() => {
    setActiveSession(id ?? null);
  }, [id, setActiveSession]);

  useEffect(() => {
    if (!id) return;
    return startPopoutHost(id);
  }, [id]);

  useEffect(() => followStops(queryClient), []);

  useEffect(() => () => reapTerminals([]), [id]);

  useEffect(() => {
    if (!session) return;
    const upToDate = !isFetching && !isRefetchError;
    const planningLayout = session.status !== 'planning' && useWorkspace.getState().kind === PLANNING_KIND;
    if (planningLayout && !upToDate) return;
    const before = seen.current?.id === session.id ? seen.current.status : null;
    seen.current = { id: session.id, status: session.status };
    if (session.status === 'planning') {
      if (upToDate) applyKind(PLANNING_KIND);
    } else if (planningLayout) {
      adoptKind(session.kind);
      if (before === 'planning') revealPanel('feed');
    } else if (upToDate) {
      applyKind(session.kind);
    }
  }, [session, isFetching, isRefetchError, applyKind, adoptKind, revealPanel]);

  if (isLoading && !session) {
    return (
      <div className="grid h-full place-items-center">
        <Spinner />
      </div>
    );
  }
  if (!session && errorStatus(error) === 404) {
    return (
      <Empty>
        <div>
          <p className="m-0">This session was not found. It may have been deleted.</p>
          <Link to="/sessions" className="btn mt-3 inline-flex">
            Go to sessions
          </Link>
        </div>
      </Empty>
    );
  }
  return <Workspace />;
}
