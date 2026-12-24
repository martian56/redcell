import { useState } from 'react';
import { useUI } from '@/store/ui';
import { useRunEvents } from '@/features/hooks';
import { hhmmss } from '@/lib/format';
import { cn } from '@/lib/cn';
import { eventText, isFeedEvent } from '@/lib/plan';
import { Empty } from '@/components/ui/primitives';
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

function FeedRow({ e }: { e: EventMsg }) {
  const [open, setOpen] = useState(false);
  const t = tagFor(e.type);
  const isThought = e.type === 'thought';
  const collapsible = isThought && e.text.length > 180;
  return (
    <div className="grid grid-cols-[58px_96px_1fr] items-baseline gap-3 border-b border-border px-3 py-1.5 text-xs hover:bg-panel2">
      <span className="font-mono text-[11px] text-faint">{hhmmss(e.ts)}</span>
      <span className="truncate font-mono text-[11px] text-muted">{e.source}</span>
      <span
        className={cn(
          'text-text',
          isThought && 'italic text-muted',
          collapsible && 'cursor-pointer',
          collapsible && !open && 'line-clamp-3',
        )}
        onClick={collapsible ? () => setOpen((o) => !o) : undefined}
        title={collapsible ? (open ? 'Click to collapse' : 'Click to expand reasoning') : undefined}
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

export function LiveFeedPanel() {
  const runId = useUI((s) => s.activeRunId);
  const events = useRunEvents(runId, 80).filter(isFeedEvent);

  if (!runId) return <Empty>No active run.</Empty>;
  if (events.length === 0) return <Empty>Waiting for activity…</Empty>;

  return (
    <div className="h-full overflow-auto">
      {events.map((e) => (
        <FeedRow key={e.id} e={e} />
      ))}
    </div>
  );
}
