import { useEffect, useRef } from 'react';
import type { UrlHistory } from '@/lib/urlState';

export function usePinnedSession(
  sessionId: string,
  sessionParam: string,
  listUpdatedAt: number,
  setSessionId: (id: string, mode?: UrlHistory) => void,
) {
  const linked = useRef({ param: '', listUpdatedAt: 0 });

  useEffect(() => {
    if (linked.current.param !== sessionParam) linked.current = { param: sessionParam, listUpdatedAt };
    if (!sessionId || sessionParam === sessionId) return;
    if (sessionParam && listUpdatedAt <= linked.current.listUpdatedAt) return;
    setSessionId(sessionId, 'replace');
  }, [sessionId, sessionParam, listUpdatedAt, setSessionId]);
}
