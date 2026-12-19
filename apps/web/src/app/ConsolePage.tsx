import { useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';
import { useSession } from '@/features/hooks';
import { usePanelHints } from '@/features/panelHints';
import { startPopoutHost } from '@/lib/popout';
import { Spinner } from '@/components/ui/primitives';
import { Workspace } from './Workspace';

export function ConsolePage() {
  const { id } = useParams();
  const setActiveSession = useUI((s) => s.setActiveSession);
  const setActiveRun = useUI((s) => s.setActiveRun);
  const applyKind = useWorkspace((s) => s.applyKind);
  const activeRunId = useUI((s) => s.activeRunId);
  const { data: session, isLoading } = useSession(id ?? null);
  usePanelHints(session?.id === id ? activeRunId : null, session?.kind);

  useEffect(() => {
    setActiveSession(id ?? null);
  }, [id, setActiveSession]);

  useEffect(() => {
    if (!id) return;
    return startPopoutHost(id);
  }, [id]);

  useEffect(() => {
    if (session) {
      setActiveRun(session.activeRunId ?? null);
      applyKind(session.kind);
    }
  }, [session, setActiveRun, applyKind]);

  if (isLoading && !session) {
    return (
      <div className="grid h-full place-items-center">
        <Spinner />
      </div>
    );
  }
  return <Workspace />;
}
