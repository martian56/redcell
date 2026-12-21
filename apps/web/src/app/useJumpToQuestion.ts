import { useCallback, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';
import { openPanelWindow } from '@/lib/popout';
import { useIsMobile } from '@/lib/useIsMobile';
import { writeUrlParams } from '@/lib/urlState';

export const ASK_PARAM = 'ask';

export function useJumpToQuestion() {
  const isMobile = useIsMobile();
  const location = useLocation();
  const navigate = useNavigate();
  const sessionId = useUI((s) => s.activeSessionId);
  const focusQuestion = useUI((s) => s.focusQuestion);
  return useCallback(
    (messageId: string | null | undefined, runId?: string | null, extra: Record<string, string | null> = {}) => {
      const fromLink = Object.keys(extra).length > 0;
      if (isMobile) {
        writeUrlParams(location, navigate, { tab: 'chat', ...extra }, fromLink ? 'replace' : 'push');
      } else {
        if (fromLink) writeUrlParams(location, navigate, extra, 'replace');
        const ws = useWorkspace.getState();
        if (ws.popped.chat && sessionId) {
          openPanelWindow(sessionId, 'chat', runId ?? null, undefined, messageId);
          return;
        }
        ws.revealPanel('chat');
      }
      if (messageId) focusQuestion(messageId);
    },
    [isMobile, location, navigate, sessionId, focusQuestion],
  );
}

export function useAskParam(ready: boolean) {
  const location = useLocation();
  const jump = useJumpToQuestion();
  const ask = new URLSearchParams(location.search).get(ASK_PARAM);
  useEffect(() => {
    if (ready && ask) jump(ask, null, { [ASK_PARAM]: null });
  }, [ready, ask, jump]);
}
