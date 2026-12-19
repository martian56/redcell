import { useNavigate } from 'react-router-dom';
import type { RecentRun, RunStatus } from '@redcell/api-client';
import { useRecentRuns, useSessions, useSetActiveRun } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { toast } from '@/components/ui/toast';
import { runConflictMessage } from '@/lib/errors';
import { runStatusWord } from './RunSwitcher';

export const RECENT_RUNS_LIMIT = 8;

const DOT_CLASS: Record<RunStatus, string> = {
  running: 'live',
  queued: 'paused',
  paused: 'paused',
  completed: 'completed',
  failed: 'failed',
  stopped: 'stopped',
  planning: 'paused',
};

export function RecentRuns({ consoleSessionId }: { consoleSessionId: string | null }) {
  const navigate = useNavigate();
  const { data: runs } = useRecentRuns(RECENT_RUNS_LIMIT);
  const { data: sessions } = useSessions();
  const shownRunId = useUI((s) => s.activeRunId);
  const setActive = useSetActiveRun();
  const setUiRun = useUI((s) => s.setActiveRun);

  if (!runs || runs.length === 0) return null;

  const open = (run: RecentRun) => {
    navigate(`/sessions/${run.sessionId}`);
    const session = sessions?.find((s) => s.id === run.sessionId);
    if (session?.activeRunId === run.id) return;
    setActive.mutate(
      { sessionId: run.sessionId, runId: run.id },
      {
        onSuccess: () => setUiRun(run.id),
        onError: (err) => toast(runConflictMessage(err) ?? 'Could not switch to that run', 'error'),
      },
    );
  };

  return (
    <div className="nav">
      <div className="sec-h">Recent runs</div>
      {runs.slice(0, RECENT_RUNS_LIMIT).map((run) => {
        const current = consoleSessionId === run.sessionId && shownRunId === run.id;
        return (
          <button
            key={run.id}
            type="button"
            className={`run ${DOT_CLASS[run.status] ?? 'stopped'}${current ? ' on' : ''}`}
            aria-current={current ? 'page' : undefined}
            aria-label={`${run.name}, ${run.sessionName}, ${runStatusWord(run.status)}`}
            data-tip={`${run.name} in ${run.sessionName}`}
            onClick={() => open(run)}
          >
            <span className="d" />
            <span className="rt">
              {run.name} <span style={{ color: 'var(--tx-4)' }}>{run.sessionName}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
