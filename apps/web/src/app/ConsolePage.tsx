import { useEffect, useRef } from 'react';
import { useParams } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { PLANNING_KIND, useWorkspace } from '@/store/workspace';
import { useSession } from '@/features/hooks';
import { usePanelHints } from '@/features/panelHints';
import { useAutoReadAloud } from '@/features/autoReadAloud';
import { startPopoutHost } from '@/lib/popout';
import { Spinner } from '@/components/ui/primitives';
import { Workspace } from './Workspace';
import { useConsoleRun } from './useConsoleRun';
import { useAskParam } from './useJumpToQuestion';
import { useWatchedAgentParam } from './panels/agents/useSelectAgent';

export function ConsolePage() {
  const { id } = useParams();
  const setActiveSession = useUI((s) => s.setActiveSession);
  const applyKind = useWorkspace((s) => s.applyKind);
  const adoptKind = useWorkspace((s) => s.adoptKind);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const seen = useRef<{ id: string; status: string } | null>(null);
  const activeRunId = useUI((s) => s.activeRunId);
  const { data: session, isLoading, isFetching } = useSession(id ?? null);
  useConsoleRun(id ?? null, session, isFetching);
  useAutoReadAloud();
  const workspaceKind = useWorkspace((s) => s.kind);
  const sessionKind = session?.status === 'planning' ? PLANNING_KIND : session?.kind;
  const settled = !!session && session.id === id && workspaceKind === sessionKind;
  useAskParam(settled);
  useWatchedAgentParam(settled);
  usePanelHints(
    session?.id === id && session?.status !== 'planning' ? activeRunId : null,
    session?.status === 'planning' ? undefined : session?.kind,
  );

  useEffect(() => {
    setActiveSession(id ?? null);
  }, [id, setActiveSession]);

  useEffect(() => {
    if (!id) return;
    return startPopoutHost(id);
  }, [id]);

  useEffect(() => {
    if (!session) return;
    const before = seen.current?.id === session.id ? seen.current.status : null;
    seen.current = { id: session.id, status: session.status };
    if (session.status === 'planning') {
      applyKind(PLANNING_KIND);
    } else if (before === 'planning') {
      adoptKind(session.kind);
      revealPanel('feed');
    } else {
      applyKind(session.kind);
    }
  }, [session, applyKind, adoptKind, revealPanel]);

  if (isLoading && !session) {
    return (
      <div className="grid h-full place-items-center">
        <Spinner />
      </div>
    );
  }
  return <Workspace />;
}
