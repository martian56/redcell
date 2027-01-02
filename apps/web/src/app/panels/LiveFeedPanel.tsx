import { useState } from 'react';
import { useUI } from '@/store/ui';
import { useRun, useRunEventLog } from '@/features/hooks';
import { hhmmss } from '@/lib/format';
import { cn } from '@/lib/cn';
import { LoadError } from '@/components/ui/LoadError';
import { eventText, isFeedEvent } from '@/lib/plan';
import { Empty, Spinner } from '@/components/ui/primitives';
import { Reconnecting } from '@/components/ui/Reconnecting';
import type { EventMsg, EventType } from '@redcell/api-client';

type FeedType = Exclude<EventType, 'panel_hint'>;

const TAG: Record<FeedType, { label: string; color: string }> = {
  tool: { label: 'TOOL', color: 'var(--color-low)' },
  finding: { label: 'FIND', color: 'var(--color-accent)' },
  net: { label: 'NET', color: 'var(--color-live)' },
  steer: { label: 'STEER', color: 'var(--color-med)' },
  error: { label: 'ERR', color: 'var(--color-crit)' },
  thought: { label: 'THINK', color: 'var(--color-info)' },
  plan: { label: 'PLAN', color: 'var(--color-muted)' },
  knowledge: { label: 'KNOW', color: 'var(--color-muted)' },
  compaction: { label: 'CTX', color: 'var(--color-muted)' },
};

function tagFor(type: EventType) {
  return TAG[type as FeedType] ?? { label: String(type).toUpperCase().slice(0, 5), color: 'var(--color-muted)' };
}

function FeedRow({ e, sameSource }: { e: EventMsg; sameSource: boolean }) {
  const [open, setOpen] = useState(false);
  const t = tagFor(e.type);
  const isThought = e.type === 'thought';
  const collapsible = isThought && e.text.length > 180;
  const time = hhmmss(e.ts);
  return (
    <div
      className={cn(
        'flex flex-col gap-0.5 px-3 py-1.5 text-xs hover:bg-panel2',
        '@[560px]:grid @[560px]:grid-cols-[58px_96px_1fr] @[560px]:items-baseline @[560px]:gap-3',
        !sameSource && 'border-t border-border first:border-t-0',
      )}
    >
      <span
        className={cn(
          'flex items-baseline gap-2 font-mono text-[11px] @[560px]:contents',
          sameSource && 'hidden @[560px]:contents',
        )}
      >
        <span className="order-2 ml-auto text-faint @[560px]:order-none @[560px]:ml-0">
          {time}
        </span>
        <span className={cn('order-1 truncate text-muted @[560px]:order-none', sameSource && '@[560px]:invisible')}>
          {e.source}
        </span>
      </span>
      <span
        className={cn(
          'min-w-0 text-text',
          isThought && 'italic text-muted',
          collapsible && 'cursor-pointer',
          collapsible && !open && 'line-clamp-3',
        )}
        onClick={collapsible ? () => setOpen((o) => !o) : undefined}
        title={collapsible ? (open ? 'Click to collapse' : 'Click to expand reasoning') : time}
      >
        <span
          className="mr-2 rounded-[3px] px-1.5 py-0.5 font-mono text-[9px] font-bold not-italic"
          style={{ color: t.color, backgroundColor: `color-mix(in srgb, ${t.color} 18%, transparent)` }}
        >
          {t.label}
        </span>
        {eventText(e)}
      </span>
    </div>
  );
}

const EVENTS_PAGE = 80;

export function LiveFeedPanel() {
  const runId = useUI((s) => s.activeRunId);
  const { data: run } = useRun(runId);
  const log = useRunEventLog(runId, EVENTS_PAGE);
  const events = log.events.filter(isFeedEvent);
  const ended = run?.status === 'completed' || run?.status === 'failed' || run?.status === 'stopped';

  if (!runId) return <Empty>No active run.</Empty>;

  return (
    <div className="flex h-full flex-col">
      <Reconnecting link={`events:${runId}`} />
      <div className="@container min-h-0 flex-1 overflow-auto">
        {events.length === 0 && log.failed ? <LoadError what="the activity" onRetry={log.retry} /> : null}
        {events.length === 0 && !log.failed && !log.loaded ? (
          <div role="status" aria-label="Loading activity" className="grid h-full place-items-center">
            <Spinner />
          </div>
        ) : null}
        {events.length === 0 && !log.failed && log.loaded ? (
          <Empty>{ended ? 'This run has no recorded activity.' : 'Waiting for activity.'}</Empty>
        ) : null}
        {events.map((e, i) => (
          <FeedRow key={e.id} e={e} sameSource={events[i - 1]?.source === e.source} />
        ))}
        {!log.failed && (log.hasMore || log.loadMoreFailed) ? (
          <div className={cn('flex flex-col items-center gap-1 px-3 py-2', events.length > 0 && 'border-t border-border')}>
            {log.loadMoreFailed ? (
              <span role="alert" className="text-[11px] text-faint">
                Could not load earlier activity.
              </span>
            ) : null}
            {log.hasMore ? (
              <button
                type="button"
                disabled={log.loadingMore}
                aria-busy={log.loadingMore}
                onClick={() => void log.loadMore()}
                className="rounded-[var(--radius)] px-3 py-1 text-[12px] text-faint hover:bg-panel2 hover:text-text disabled:opacity-50 phone:min-h-[var(--rc-tap-min)]"
              >
                {log.loadingMore ? 'Loading...' : 'Show earlier'}
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
