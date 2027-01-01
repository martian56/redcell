import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useApi } from '@/lib/api';
import { useUI } from '@/store/ui';
import { useRun, useRuns } from '@/features/hooks';
import { notifyToast } from '@/components/ui/toast';
import { browserNotify, requestNotifyPermission } from '@/lib/notify';
import type { EventMsg, Notification, RunStatus } from '@redcell/api-client';
import { LIVE_RUN_STATUSES, liveRunOf, runPath, sessionPath } from './useConsoleRun';

// Headless: bridges the active run's chat/event streams to in-app toasts and
// browser notifications. Mounted once at the app root.

// The notification is sent just before the finding is committed.
const FINDING_SAVED_MS = 1000;
const BUDGET_STOP_TITLE = 'Run stopped at the budget limit';

function severityFromText(text: string): string | null {
  const m = text.match(/^\[(critical|high|medium|low|info)\]/i);
  return m && m[1] ? m[1].toLowerCase() : null;
}

export function LiveNotifier() {
  const api = useApi();
  const shownRunId = useUI((s) => s.activeRunId);
  const sessionId = useUI((s) => s.activeSessionId);
  const { data: runs } = useRuns(sessionId);
  const runId = liveRunOf(runs)?.id ?? shownRunId;
  const { data: run } = useRun(runId);
  const navigate = useNavigate();
  const lastStatus = useRef<RunStatus | null>(null);
  const lastRunId = useRef<string | null>(null);

  const focusRun = (id: string | null) => {
    if (sessionId) navigate(id ? runPath(sessionId, id) : sessionPath(sessionId));
  };
  const focusSession = () => focusRun(runId);

  const qc = useQueryClient();

  // Ask for notification permission once (best effort; harmless if blocked).
  useEffect(() => {
    void requestNotifyPermission();
  }, []);

  useEffect(() => {
    const onNotif = (n: Notification) => {
      void qc.invalidateQueries({ queryKey: ['notifications'] });
      if (n.kind === 'finding') setTimeout(() => void qc.invalidateQueries({ queryKey: ['findings'] }), FINDING_SAVED_MS);
      const open = () => {
        if (n.link) navigate(n.link.startsWith('/') ? n.link : `/${n.link}`);
      };
      const question = n.kind === 'operator_question';
      const approval = n.kind === 'operator_approval';
      if (question || approval) {
        void qc.invalidateQueries({ queryKey: ['run'] });
        void qc.invalidateQueries({ queryKey: ['runs'] });
        void qc.invalidateQueries({ queryKey: ['recent-runs'] });
        void qc.invalidateQueries({ queryKey: ['session'] });
        void qc.invalidateQueries({ queryKey: ['sessions'] });
        if (approval) void qc.invalidateQueries({ queryKey: ['interception-events'] });
        browserNotify(
          approval ? 'REDCELL: a run is waiting for approval' : 'REDCELL: a run is waiting for your answer',
          {
            body: n.body?.slice(0, 180),
            tag: `${approval ? 'a' : 'q'}-${n.id}`,
            requireInteraction: true,
            onClick: open,
          },
        );
      }
      const failed = question || approval || n.kind === 'run_failed' || n.kind === 'report_failed';
      const severity = n.kind === 'finding' ? /^(critical|high) finding/i.exec(n.title)?.[1]?.toLowerCase() : undefined;
      const tone =
        failed || severity === 'critical'
          ? 'critical'
          : severity === 'high' || n.title === BUDGET_STOP_TITLE
            ? 'warning'
            : 'success';
      notifyToast({ title: n.title, body: n.body?.slice(0, 160), tone, onClick: open });
    };
    return api.notifications.subscribe(onNotif);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!runId) return;
    const onChat = () => {
      void qc.invalidateQueries({ queryKey: ['run', runId] });
      void qc.invalidateQueries({ queryKey: ['runs', sessionId] });
      void qc.invalidateQueries({ queryKey: ['recent-runs'] });
    };
    const onEvent = (e: EventMsg) => {
      const text = e.text || '';
      if (e.source === 'interception') {
        void qc.invalidateQueries({ queryKey: ['interception-events', sessionId] });
        void qc.invalidateQueries({ queryKey: ['run', runId] });
        void qc.invalidateQueries({ queryKey: ['runs', sessionId] });
        void qc.invalidateQueries({ queryKey: ['recent-runs'] });
        void qc.invalidateQueries({ queryKey: ['session', sessionId] });
        void qc.invalidateQueries({ queryKey: ['sessions'] });
      } else if (e.source === 'listener' && /reverse shell/i.test(text)) {
        void qc.invalidateQueries({ queryKey: ['shells', sessionId] });
        void qc.invalidateQueries({ queryKey: ['listeners', sessionId] });
        notifyToast({ title: 'Reverse shell caught', body: text, tone: 'success', onClick: focusSession });
        browserNotify('REDCELL: reverse shell caught', { body: text, tag: `rs-${runId}`, onClick: focusSession });
      } else if (e.type === 'finding') {
        const sev = severityFromText(text);
        if (sev === 'critical' || sev === 'high') {
          browserNotify(`REDCELL: ${sev} finding`, { body: text, tag: `f-${e.id}`, onClick: focusSession });
        }
      } else if (e.type === 'net' && text.startsWith('intel: ')) {
        void qc.invalidateQueries({ queryKey: ['intel', sessionId] });
      } else if (e.type === 'net' && text.startsWith('saved file ')) {
        void qc.invalidateQueries({ queryKey: ['files', sessionId] });
      }
    };
    const un1 = api.chat.subscribe(runId, onChat, (up) => up && onChat());
    const un2 = api.events.subscribe(runId, onEvent);
    return () => {
      un1();
      un2();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, runId, sessionId]);

  // Run status transitions -> completed / failed / stopped by a limit.
  useEffect(() => {
    const prevId = lastRunId.current;
    const prev = lastStatus.current;
    const ended = prevId && prevId !== runId ? runs?.find((r) => r.id === prevId) : run;
    lastStatus.current = run?.status ?? null;
    lastRunId.current = runId;
    if (!ended || !prev || ended.status === prev) return;
    if (ended.id !== runId && !LIVE_RUN_STATUSES.has(prev)) return;
    const tag = `st-${ended.id}`;
    const onClick = () => focusRun(ended.id);
    if (ended.status === 'completed' || ended.status === 'failed') {
      browserNotify(ended.status === 'completed' ? 'REDCELL: run completed' : 'REDCELL: run failed', { tag, onClick });
    }
    const reason = ended.failureReason?.trim();
    if (ended.status === 'stopped' && reason) {
      browserNotify('REDCELL: run stopped at the budget limit', { body: reason, tag, onClick });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.status, runId]);

  return null;
}
