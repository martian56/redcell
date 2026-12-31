import type { PlanTask, PlanTaskStatus, RunStatus } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { useUI } from '@/store/ui';
import { usePlan, useRun } from '@/features/hooks';
import { planSummary } from '@/lib/plan';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Icon, type IconName } from '@/components/ui/Icon';

const MARK: Record<PlanTaskStatus, { icon: IconName; label: string; className: string }> = {
  pending: { icon: 'square', label: 'Pending', className: 'text-faint' },
  in_progress: { icon: 'dot', label: 'In progress', className: 'text-accent' },
  done: { icon: 'check', label: 'Done', className: 'text-live' },
  dropped: { icon: 'close', label: 'Dropped', className: 'text-faint' },
};

function markFor(status: PlanTaskStatus) {
  return MARK[status] ?? MARK.pending;
}

function TaskRow({ task }: { task: PlanTask }) {
  const mark = markFor(task.status);
  const done = task.status === 'done';
  const dropped = task.status === 'dropped';
  const active = task.status === 'in_progress';
  return (
    <li
      className="flex gap-2.5 border-b border-border px-3 py-2 text-xs hover:bg-panel2"
      aria-current={active ? 'step' : undefined}
    >
      <span className={cn('mt-px flex-none', mark.className)}>
        <Icon name={mark.icon} size={14} />
      </span>
      <div className="min-w-0 flex-1">
        <span className="sr-only">{mark.label}: </span>
        <span
          className={cn(
            'break-words',
            active && 'font-medium text-text',
            done && 'text-muted',
            dropped && 'text-faint line-through',
            task.status === 'pending' && 'text-text',
          )}
        >
          {task.title}
        </span>
        {task.note ? (
          <p className={cn('mt-0.5 break-words text-[11px]', done || dropped ? 'text-faint' : 'text-muted')}>
            {dropped ? <span className="sr-only">Reason: </span> : null}
            {task.note}
          </p>
        ) : null}
      </div>
    </li>
  );
}

const ENDED: RunStatus[] = ['completed', 'stopped', 'failed'];

export function PlanPanel() {
  const runId = useUI((s) => s.activeRunId);
  const { data: run, isLoading: runLoading } = useRun(runId);
  const query = usePlan(runId);
  const { data, isLoading } = query;
  const tasks = data ?? run?.plan;

  if (!runId) return <Empty>No active run.</Empty>;
  if (loadFailed(query) && !tasks) return <LoadError what="the plan" onRetry={query.refetch} />;
  if ((isLoading && !tasks) || (runLoading && !tasks?.length)) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!tasks || tasks.length === 0) {
    return (
      <Empty>
        {run && ENDED.includes(run.status)
          ? 'This run ended without a plan.'
          : 'No plan yet. The orchestrator writes one when a run starts.'}
      </Empty>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex-none border-b border-border bg-bg2 px-3 py-1.5 font-mono text-[11px] text-muted" aria-live="polite">
        {planSummary(tasks)}
      </div>
      <ol className="min-h-0 flex-1 overflow-auto" aria-label="Plan tasks">
        {tasks.map((t) => (
          <TaskRow key={t.id} task={t} />
        ))}
      </ol>
    </div>
  );
}
