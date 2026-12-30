import type { RunStatus } from '@redcell/api-client';
import { useRecentRuns } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { runStatusWord } from './RunSwitcher';
import { useOpenRun } from './useConsoleRun';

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
  const { data: runs } = useRecentRuns(RECENT_RUNS_LIMIT);
  const shownRunId = useUI((s) => s.activeRunId);
  const openRun = useOpenRun();

  if (!runs || runs.length === 0) return null;

  return (
    <div className="nav">
      <div className="sec-h">Recent runs</div>
      {runs.slice(0, RECENT_RUNS_LIMIT).map((run) => {
        const current = consoleSessionId === run.sessionId && shownRunId === run.id;
        const wait = run.waitingForOperator ?? null;
        const approval = wait?.kind === 'approval';
        return (
          <button
            key={run.id}
            type="button"
            className={`run ${DOT_CLASS[run.status] ?? 'stopped'}${wait ? ' waiting' : ''}${current ? ' on' : ''}`}
            aria-current={current ? 'page' : undefined}
            aria-label={`${run.sessionName}, ${run.name}, ${wait ? (approval ? 'Waiting for approval' : 'Waiting for you') : runStatusWord(run.status)}`}
            data-tip={
              wait
                ? approval
                  ? `${run.name} is waiting for approval`
                  : `${run.name} is waiting for your answer`
                : `${run.name} in ${run.sessionName}`
            }
            onClick={() => openRun(run.sessionId, run.id, approval ? null : wait?.messageId, approval ? wait?.eventId : null)}
          >
            <span className="d" />
            <span className="rt">
              <span>{run.sessionName}</span> <span style={{ color: 'var(--tx-4)' }}>{run.name}</span>
            </span>
            {wait ? <span className="rw">Waiting</span> : null}
          </button>
        );
      })}
    </div>
  );
}
