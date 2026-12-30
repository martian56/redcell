import { cn } from '@/lib/cn';
import { AGENT_GROUPS, GROUP_TONE, type AgentGroup } from '@/features/agents';
import type { AgentSort } from '@/features/usage';
import { StatusDot } from '@/components/ui/primitives';
import { Dropdown, type DropdownOption } from '@/components/ui/Dropdown';
import { Icon } from '@/components/ui/Icon';

export type AgentView = 'list' | 'graph';

const VIEWS: { value: AgentView; label: string }[] = [
  { value: 'list', label: 'List' },
  { value: 'graph', label: 'Graph' },
];

const SORTS: DropdownOption<AgentSort>[] = [
  { value: 'status', label: 'Status' },
  { value: 'tokens', label: 'Tokens' },
  { value: 'cost', label: 'Cost' },
  { value: 'context', label: 'Context' },
];

export function AgentToolbar({
  counts,
  groups,
  onGroups,
  q,
  onQ,
  view,
  onView,
  showViews,
  sort,
  onSort,
}: {
  counts: Record<AgentGroup, number>;
  groups: AgentGroup[];
  onGroups: (groups: AgentGroup[]) => void;
  q: string;
  onQ: (q: string) => void;
  view: AgentView;
  onView: (view: AgentView) => void;
  showViews: boolean;
  sort: AgentSort;
  onSort: (sort: AgentSort) => void;
}) {
  const shown = AGENT_GROUPS.filter((g) => counts[g] > 0 || groups.includes(g));
  const toggle = (g: AgentGroup) =>
    onGroups(AGENT_GROUPS.filter((x) => (x === g ? !groups.includes(g) : groups.includes(x))));

  return (
    <div className="flex flex-none flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-border bg-bg2 px-3 py-1.5">
      {shown.length ? (
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Filter by status">
          {shown.map((g) => {
            const on = groups.includes(g);
            return (
              <button
                key={g}
                type="button"
                aria-pressed={on}
                onClick={() => toggle(g)}
                className={cn(
                  'inline-flex h-7 items-center gap-1.5 rounded-[var(--radius)] border px-2 text-[11px] tabular-nums',
                  on ? 'border-accent bg-accent-dim text-text' : 'border-transparent text-muted hover:bg-panel2 hover:text-text',
                )}
              >
                <StatusDot color={GROUP_TONE[g]} className="h-1.5 w-1.5" />
                {counts[g]} {g}
              </button>
            );
          })}
        </div>
      ) : null}
      <input
        value={q}
        onChange={(e) => onQ(e.target.value)}
        data-unsaved={false}
        placeholder="Search agents..."
        aria-label="Search agents by name, objective or action"
        className="h-7 min-w-[120px] flex-1 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-text outline-none placeholder:text-faint focus:border-accent"
      />
      {view === 'list' ? (
        <Dropdown
          value={sort}
          options={SORTS}
          onChange={onSort}
          align="right"
          width={128}
          trigger={
            <span className="inline-flex h-7 items-center gap-1.5 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-muted hover:text-text">
              Sort by {SORTS.find((s) => s.value === sort)?.label?.toString().toLowerCase()}
              <Icon name="chevronDown" size={11} className="text-faint" />
            </span>
          }
        />
      ) : null}
      {showViews ? (
        <div className="flex h-7 flex-none items-center rounded-[var(--radius)] border border-border bg-bg p-0.5" role="group" aria-label="View">
          {VIEWS.map((v) => (
            <button
              key={v.value}
              type="button"
              aria-pressed={v.value === view}
              onClick={() => onView(v.value)}
              className={cn(
                'h-full rounded-[5px] px-2.5 text-[11px] font-medium',
                v.value === view ? 'bg-elev text-text' : 'text-faint hover:text-text',
              )}
            >
              {v.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
