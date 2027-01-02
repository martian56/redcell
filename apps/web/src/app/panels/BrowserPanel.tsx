import { useCallback, useEffect, useRef, useState } from 'react';
import RFB from '@novnc/novnc';
import { useUI } from '@/store/ui';
import { useApi } from '@/lib/api';
import { onBeforeSignOut } from '@/lib/beforeSignOut';
import { cn } from '@/lib/cn';
import { Button, Empty } from '@/components/ui/primitives';

type Owner = 'operator' | 'agent';
type Held = {
  sessionId: string;
  claim: string;
  releasing: boolean;
  active: boolean;
  seen: boolean;
  superseded: boolean;
};
type Release = { sessionId: string; stored: Promise<boolean>; done: Promise<string | null> };
type Status = 'idle' | 'starting' | 'connecting' | 'connected' | 'disconnected' | 'error';

const RELEASE_RETRY_MS = [1000, 3000, 10000];

const newClaim = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('');

const isUnauthorized = (err: unknown) =>
  typeof err === 'object' && err !== null && (err as { status?: unknown }).status === 401;

async function retryRelease(first: Promise<{ owner: string }>, release: () => Promise<{ owner: string }>) {
  let attempt = first;
  for (const delay of RELEASE_RETRY_MS) {
    try {
      return (await attempt).owner;
    } catch (err) {
      if (isUnauthorized(err)) return null;
      await new Promise((resolve) => setTimeout(resolve, delay));
      attempt = release();
    }
  }
  return attempt.then(
    (result) => result.owner,
    () => null,
  );
}

export function BrowserPanel() {
  const sessionId = useUI((s) => s.activeSessionId);
  const api = useApi();
  const screenRef = useRef<HTMLDivElement>(null);
  const rfbRef = useRef<RFB | null>(null);
  const heldRef = useRef<Held | null>(null);
  const releaseRef = useRef<Release | null>(null);
  const pendingRef = useRef<Owner | null>(null);
  const changeRef = useRef(0);
  const lastStreamRevRef = useRef(-1);
  const streamSeqRef = useRef(0);
  const sessionIdRef = useRef(sessionId);
  const attemptRef = useRef(0);
  const [status, setStatus] = useState<Status>('idle');
  const [detail, setDetail] = useState('');
  const [operator, setOperator] = useState(false);
  const [serverOwner, setServerOwner] = useState<Owner | null>(null);
  const [pending, setPending] = useState<Owner | null>(null);
  const [controlFailed, setControlFailed] = useState(false);

  const markPending = useCallback((owner: Owner | null) => {
    pendingRef.current = owner;
    setPending(owner);
  }, []);

  useEffect(() => {
    sessionIdRef.current = sessionId;
  }, [sessionId]);

  const teardown = useCallback(
    (retry = true) => {
      attemptRef.current += 1;
      const held = heldRef.current;
      heldRef.current = null;
      if (held?.active) {
        const release = () => api.browser.control(held.sessionId, 'agent', { claim: held.claim, ifHeld: true });
        const first = release();
        const stored = first.then(
          () => true,
          () => false,
        );
        const done = retry
          ? retryRelease(first, release)
          : first.then(
              (result) => result.owner,
              () => null,
            );
        const entry = { sessionId: held.sessionId, stored, done };
        releaseRef.current = entry;
        void done.then(() => {
          if (releaseRef.current === entry) releaseRef.current = null;
        });
      }
      const rfb = rfbRef.current;
      rfbRef.current = null;
      rfb?.disconnect();
    },
    [api],
  );

  const connect = useCallback(async () => {
    if (!sessionId || !screenRef.current) return;
    teardown();
    const attempt = attemptRef.current;
    changeRef.current += 1;
    markPending(null);
    setControlFailed(false);
    // Ownership is per session: never carry the previous session's control state over.
    setOperator(false);
    setServerOwner(null);
    setDetail('');
    setStatus('starting');
    const release = releaseRef.current;
    if (release?.sessionId === sessionId) {
      await release.stored;
      if (attempt !== attemptRef.current) return;
    }
    const started = await api.browser
      .start(sessionId)
      .catch(() => ({ ok: false, detail: 'could not reach the API', owner: undefined }));
    if (attempt !== attemptRef.current || sessionId !== sessionIdRef.current) return;
    if (started.owner) setServerOwner((current) => current ?? started.owner ?? null);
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
  }, [sessionId, api, teardown, markPending]);

  useEffect(() => {
    if (!sessionId) return;
    lastStreamRevRef.current = -1;
    streamSeqRef.current = 0;
    return api.browser.subscribe(sessionId, ({ owner, claim, rev }) => {
      if (sessionIdRef.current !== sessionId) return;
      if (rev !== undefined) {
        if (rev <= lastStreamRevRef.current) return;
        lastStreamRevRef.current = rev;
      }
      streamSeqRef.current += 1;
      const held = heldRef.current;
      const isMine = owner === 'operator' && !!held && !held.releasing && claim === held.claim;
      if (isMine) {
        held.active = true;
        held.seen = true;
        held.superseded = false;
      } else if (held && !held.releasing) {
        if (owner === 'operator' && claim && claim !== held.claim) {
          held.active = false;
          held.superseded = true;
        } else if (held.seen || pendingRef.current !== 'operator') {
          held.active = false;
          if (held.seen) held.superseded = true;
        }
      }
      if (rfbRef.current) rfbRef.current.viewOnly = !isMine;
      setOperator(isMine);
      setServerOwner(owner);
    });
  }, [sessionId, api]);

  useEffect(() => {
    void connect();
    const onPageHide = () => teardown();
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) void connect();
    };
    window.addEventListener('pagehide', onPageHide);
    window.addEventListener('pageshow', onPageShow);
    const forgetSignOut = onBeforeSignOut(() => {
      teardown(false);
      return releaseRef.current?.stored;
    });
    return () => {
      forgetSignOut();
      window.removeEventListener('pagehide', onPageHide);
      window.removeEventListener('pageshow', onPageShow);
      teardown();
    };
  }, [connect, teardown]);

  const changeControl = async (owner: Owner) => {
    const take = owner === 'operator';
    if (!sessionId || pendingRef.current === 'agent' || (take && pendingRef.current)) return;
    const target = sessionId;
    const attempt = attemptRef.current;
    const change = ++changeRef.current;
    if (take && (!heldRef.current || heldRef.current.releasing || !heldRef.current.active)) {
      heldRef.current = {
        sessionId: target,
        claim: newClaim(),
        releasing: false,
        active: true,
        seen: false,
        superseded: false,
      };
    }
    const held = heldRef.current?.active ? heldRef.current : null;
    if (held && !take) held.releasing = true;
    const streamSeqAtStart = streamSeqRef.current;
    markPending(owner);
    setControlFailed(false);
    const isStale = () =>
      sessionIdRef.current !== target || attemptRef.current !== attempt || changeRef.current !== change;
    try {
      const result = await api.browser.control(target, owner, held ? { claim: held.claim } : undefined);
      if (isStale()) return;
      if (
        (result.rev !== undefined && result.rev < lastStreamRevRef.current) ||
        (result.rev === undefined &&
          ((streamSeqRef.current !== streamSeqAtStart && (take ? Boolean(held?.superseded) : true)) ||
            (take && Boolean(held?.superseded))))
      ) {
        if (!take && heldRef.current === held) heldRef.current = null;
        return;
      }
      if (result.rev !== undefined && result.rev > lastStreamRevRef.current) {
        lastStreamRevRef.current = result.rev;
      }
      const serverIsOperator = result.owner === 'operator';
      const holds =
        take &&
        serverIsOperator &&
        (result.claim === undefined || !held || result.claim === held.claim);
      if (holds && held && heldRef.current === held) {
        held.active = true;
        held.superseded = false;
      } else if ((!take || !holds) && heldRef.current === held) {
        heldRef.current = null;
      }
      if (rfbRef.current) rfbRef.current.viewOnly = !holds;
      setOperator(holds);
      setServerOwner(serverIsOperator ? 'operator' : 'agent');
    } catch {
      if (held && !take && heldRef.current === held) held.releasing = false;
      if (!isStale()) setControlFailed(true);
    } finally {
      if (changeRef.current === change) markPending(null);
    }
  };

  if (!sessionId) return <Empty>No active session.</Empty>;

  const hasError = status === 'error' || controlFailed || detail !== '';

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none items-center gap-2 border-b border-border bg-bg2 px-3 py-2">
        <span className="flex-none font-mono text-[10px] uppercase tracking-wider text-faint">Browser</span>
        <span className={cn('min-w-0 font-mono text-[10px] text-muted', hasError ? 'whitespace-normal break-words' : 'truncate')}>
          {status}
          {operator ? ' · you have control' : serverOwner ? ` · ${serverOwner} has control` : ''}
          {controlFailed ? ' · could not change control, try again' : ''}
          {detail ? ` · ${detail}` : ''}
        </span>
        <div className="ml-auto flex flex-none gap-2">
          {status === 'connected' && !operator && (
            <Button
              variant="subtle"
              className="h-6 flex-none px-2 text-[11px]"
              disabled={pending !== null}
              aria-busy={pending === 'operator'}
              onClick={() => void changeControl('operator')}
            >
              Take control
            </Button>
          )}
          {(operator || serverOwner === 'operator') && (
            <Button
              variant="subtle"
              className="h-6 flex-none px-2 text-[11px]"
              disabled={pending === 'agent'}
              aria-busy={pending === 'agent'}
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
