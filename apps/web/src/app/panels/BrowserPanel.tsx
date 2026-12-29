import { useCallback, useEffect, useRef, useState } from 'react';
import RFB from '@novnc/novnc';
import { useUI } from '@/store/ui';
import { useApi } from '@/lib/api';
import { Button, Empty } from '@/components/ui/primitives';

type Owner = 'operator' | 'agent';
type Status = 'idle' | 'starting' | 'connecting' | 'connected' | 'disconnected' | 'error';

export function BrowserPanel() {
  const sessionId = useUI((s) => s.activeSessionId);
  const api = useApi();
  const screenRef = useRef<HTMLDivElement>(null);
  const rfbRef = useRef<RFB | null>(null);
  const heldSessionRef = useRef<string | null>(null);
  const pendingControlRef = useRef<Promise<void> | null>(null);
  const busyRef = useRef(false);
  const sessionIdRef = useRef(sessionId);
  const attemptRef = useRef(0);
  const [status, setStatus] = useState<Status>('idle');
  const [detail, setDetail] = useState('');
  const [operator, setOperator] = useState(false);
  const [serverOwner, setServerOwner] = useState<Owner | null>(null);

  useEffect(() => {
    sessionIdRef.current = sessionId;
  }, [sessionId]);

  const requestControl = useCallback(
    (target: string, owner: Owner) => {
      const send = () => api.browser.control(target, owner);
      const request = pendingControlRef.current ? pendingControlRef.current.then(send) : send();
      const settle = () => {
        if (pendingControlRef.current === settled) pendingControlRef.current = null;
      };
      const settled: Promise<void> = request.then(settle, settle);
      pendingControlRef.current = settled;
      return request;
    },
    [api],
  );

  const teardown = useCallback(() => {
    attemptRef.current += 1;
    const held = heldSessionRef.current;
    heldSessionRef.current = null;
    if (held) requestControl(held, 'agent').catch(() => undefined);
    const rfb = rfbRef.current;
    rfbRef.current = null;
    rfb?.disconnect();
  }, [requestControl]);

  const connect = useCallback(async () => {
    if (!sessionId || !screenRef.current) return;
    teardown();
    const attempt = attemptRef.current;
    // Ownership is per session: never carry the previous session's control state over.
    setOperator(false);
    setServerOwner(null);
    setDetail('');
    setStatus('starting');
    if (pendingControlRef.current) {
      await pendingControlRef.current;
      if (attempt !== attemptRef.current) return;
    }
    const started = await api.browser
      .start(sessionId)
      .catch(() => ({ ok: false, detail: 'could not reach the API', owner: undefined }));
    if (attempt !== attemptRef.current || sessionId !== sessionIdRef.current) return;
    setServerOwner(started.owner ?? null);
    const screen = screenRef.current;
    if (!screen) return;
    if (!started.ok) {
      setStatus('error');
      setDetail(started.detail || 'could not start the browser (is a run active?)');
      return;
    }
    setStatus('connecting');
    try {
      const rfb = new RFB(screen, api.browser.vncUrl(sessionId), { shared: true });
      rfb.viewOnly = true; // view-only until the operator explicitly takes control of THIS session
      rfb.scaleViewport = true;
      rfbRef.current = rfb;
      rfb.addEventListener('connect', () => {
        if (rfbRef.current === rfb) setStatus('connected');
      });
      rfb.addEventListener('disconnect', () => {
        if (rfbRef.current !== rfb) return;
        rfbRef.current = null;
        setStatus('disconnected');
      });
    } catch {
      setStatus('error');
      setDetail('VNC connection failed');
    }
  }, [sessionId, api, teardown]);

  useEffect(() => {
    void connect();
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) void connect();
    };
    window.addEventListener('pagehide', teardown);
    window.addEventListener('pageshow', onPageShow);
    return () => {
      window.removeEventListener('pagehide', teardown);
      window.removeEventListener('pageshow', onPageShow);
      teardown();
    };
  }, [connect, teardown]);

  const changeControl = async (owner: Owner) => {
    if (!sessionId || busyRef.current) return;
    const target = sessionId;
    const attempt = attemptRef.current;
    const take = owner === 'operator';
    busyRef.current = true;
    if (take) heldSessionRef.current = target;
    try {
      await requestControl(target, owner);
      if (sessionIdRef.current !== target || attemptRef.current !== attempt) return;
      if (!take) heldSessionRef.current = null;
      if (rfbRef.current) rfbRef.current.viewOnly = !take;
      setOperator(take);
      setServerOwner(owner);
    } finally {
      busyRef.current = false;
    }
  };

  if (!sessionId) return <Empty>No active session.</Empty>;

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none items-center gap-2 border-b border-border bg-bg2 px-3 py-2">
        <span className="font-mono text-[10px] uppercase tracking-wider text-faint">Browser</span>
        <span className="min-w-0 truncate font-mono text-[10px] text-muted">
          {status}
          {operator ? ' · you have control' : serverOwner ? ` · ${serverOwner} has control` : ''}
          {detail ? ` · ${detail}` : ''}
        </span>
        <div className="ml-auto flex flex-none gap-2">
          {status === 'connected' && !operator && (
            <Button
              variant="subtle"
              className="h-6 flex-none px-2 text-[11px]"
              onClick={() => void changeControl('operator')}
            >
              Take control
            </Button>
          )}
          {(operator || serverOwner === 'operator') && (
            <Button
              variant="subtle"
              className="h-6 flex-none px-2 text-[11px]"
              onClick={() => void changeControl('agent')}
            >
              Release control
            </Button>
          )}
          {status !== 'connected' && (
            <Button
              variant="subtle"
              className="h-6 flex-none px-2 text-[11px]"
              disabled={status === 'starting' || status === 'connecting'}
              onClick={() => void connect()}
            >
              Connect
            </Button>
          )}
        </div>
      </div>
      <div ref={screenRef} className="min-h-0 flex-1 bg-black" />
    </div>
  );
}
