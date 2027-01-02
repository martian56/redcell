import { useEffect, useRef } from 'react';
import { Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { KIND_PANELS, PANEL_LABELS, SWAPPABLE, type PanelId } from '@/store/workspace';
import { useSession } from '@/features/hooks';
import { errorStatus } from '@/lib/errors';
import { openerShowsConsole, startPanelAnnouncer, type PanelAnnouncer } from '@/lib/popout';
import { writeUrlParams } from '@/lib/urlState';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError } from '@/components/ui/LoadError';
import { PanelView } from './panels/PanelView';

export function panelAllowed(panel: PanelId, kind: string): boolean {
  if (panel === 'device' && kind !== 'mobile') return false;
  const kindPanels = KIND_PANELS[kind];
  return !kindPanels || kindPanels.includes(panel);
}

export function PanelWindowPage() {
  const { id, panel } = useParams();
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const showRun = useRef<(runId: string) => void>(() => undefined);
  showRun.current = (runId) => writeUrlParams(location, navigate, { run: runId }, 'replace');
  const runParam = params.get('run');
  const askParam = params.get('ask');
  const approveParam = params.get('approve');
  const focusQuestion = useUI((s) => s.focusQuestion);
  const focusApproval = useUI((s) => s.focusApproval);
  const sessionId = id ?? null;
  const panelId = panel && SWAPPABLE.includes(panel as PanelId) ? (panel as PanelId) : null;
  const setActiveSession = useUI((s) => s.setActiveSession);
  const setActiveRun = useUI((s) => s.setActiveRun);
  const { data: session, error, isLoading, isError, refetch } = useSession(sessionId);
  const announcer = useRef<PanelAnnouncer | null>(null);
  const label = panelId ? PANEL_LABELS[panelId] : '';
  const allowed = !!session && !!panelId && panelAllowed(panelId, session.kind);

  useEffect(() => {
    setActiveSession(sessionId);
  }, [sessionId, setActiveSession]);

  useEffect(() => {
    if (session) setActiveRun(runParam ?? session.activeRunId ?? null);
  }, [session, runParam, setActiveRun]);

  const asked = useRef<string | null>(null);
  const approved = useRef<string | null>(null);
  const loaded = !!session;
  useEffect(() => {
    if (!loaded || !askParam || asked.current === askParam) return;
    asked.current = askParam;
    focusQuestion(askParam);
  }, [loaded, askParam, focusQuestion]);
  useEffect(() => {
    if (!loaded || !approveParam || approved.current === approveParam) return;
    approved.current = approveParam;
    focusApproval(approveParam);
  }, [loaded, approveParam, focusApproval]);

  useEffect(() => {
    if (!sessionId || !panelId || !allowed) return;
    const a = startPanelAnnouncer(sessionId, panelId, undefined, (runId) => showRun.current(runId));
    announcer.current = a;
    return () => {
      a.stop();
      announcer.current = null;
    };
  }, [sessionId, panelId, allowed]);

  useEffect(() => {
    if (!label) return;
    const prev = document.title;
    document.title = session?.name ? `${label}, ${session.name}` : label;
    return () => {
      document.title = prev;
    };
  }, [label, session?.name]);

  if (!sessionId) return <Navigate to="/sessions" replace />;
  if (!panelId) return <Navigate to={`/sessions/${encodeURIComponent(sessionId)}`} replace />;

  const onReturn = () => {
    announcer.current?.leave();
    const opener = window.opener as Window | null;
    if (opener && openerShowsConsole(opener, sessionId)) {
      opener.focus();
      window.close();
      return;
    }
    window.location.assign(`/sessions/${encodeURIComponent(sessionId)}`);
  };

  let body;
  if (isLoading && !session) {
    body = (
      <div className="grid h-full place-items-center">
        <Spinner />
      </div>
    );
  } else if (!session) {
    body = isError && errorStatus(error) !== 404 ? (
      <LoadError what="the session" onRetry={refetch} />
    ) : (
      <Empty>This session was not found.</Empty>
    );
  } else if (!panelAllowed(panelId, session.kind)) {
    body = <Empty>{`${label} is not part of this session.`}</Empty>;
  } else {
    body = <PanelView id={panelId} />;
  }

  return (
    <div className="pwin">
      <header className="pwin-head">
        <div className="crumb">
          <b>{session?.name ?? 'Session'}</b>
          <span className="s">/</span>
          <span className="cl">{label}</span>
        </div>
        <div className="grow" />
        <button type="button" className="btn" onClick={onReturn}>
          Return to console
        </button>
      </header>
      <main className="pwin-body">{body}</main>
    </div>
  );
}
