import type { ReactNode } from 'react';
import type { Agent } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { fmtCost, fmtDuration, fmtShort } from '@/lib/format';
import {
  AGENT_GROUPS,
  GROUP_LABEL,
  GROUP_TONE,
  agentSeconds,
  byLatestFinish,
  byStart,
  callsText,
  findingsText,
  groupOf,
  type AgentGroup,
} from '@/features/agents';
import { agentTokens, hasContext, sortAgents, type AgentSort } from '@/features/usage';
import { Empty, StatusDot } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';
import { ContextUse } from './ContextUse';

export const COLLAPSE_DONE_ABOVE = 6;

interface RowProps {
  agent: Agent;
  now: number;
  selected: boolean;
  onSelect: (id: string) => void;
}

function RowButton({ agent, selected, onSelect, className, children }: Omit<RowProps, 'now'> & { className?: string; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-current={selected ? 'true' : undefined}
      onClick={() => onSelect(agent.id)}
      className={cn(
        'block w-full border-b border-border px-3 text-left text-xs -outline-offset-2 hover:bg-panel2',
        selected && 'bg-panel2 shadow-[inset_2px_0_0_var(--color-accent)]',
        className,
      )}
    >
      {children}
    </button>
  );
}

function duration(agent: Agent, now: number): string {
  const seconds = agentSeconds(agent, now);
  return seconds === null ? '' : fmtDuration(seconds);
}

function Meta({ agent, now }: { agent: Agent; now: number }) {
  const findings = findingsText(agent);
  return (
    <span className="ml-auto flex flex-none gap-3 pl-1 font-mono text-[10.5px] tabular-nums text-faint">
      {findings ? <span className="hidden text-muted @sm:inline">{findings}</span> : null}
      <span className="hidden @sm:inline">{callsText(agent)}</span>
      <span className="min-w-[48px] text-right">{duration(agent, now)}</span>
    </span>
  );
}

function NarrowMeta({ agent }: { agent: Agent }) {
  return (
    <span className="mt-1 block pl-4 font-mono text-[10.5px] tabular-nums text-faint @sm:hidden">
      {[callsText(agent), findingsText(agent)].filter(Boolean).join(', ')}
    </span>
  );
}

function UsageLine({ agent }: { agent: Agent }) {
  const tokens = agentTokens(agent);
  if (!tokens && !hasContext(agent)) return <NarrowMeta agent={agent} />;
  return (
    <span className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-0.5 pl-4 font-mono text-[10.5px] tabular-nums text-faint">
      <ContextUse agent={agent} />
      {tokens ? <span>
          {fmtShort(tokens)}
          <span className="hidden @sm:inline"> tokens</span>
        </span> : null}
      {agent.costUsd ? <span>{fmtCost(agent.costUsd)}</span> : null}
      <span className="@sm:hidden">{callsText(agent)}</span>
      {findingsText(agent) ? <span className="@sm:hidden">{findingsText(agent)}</span> : null}
    </span>
  );
}

function OpenRow({ agent, now, selected, onSelect }: RowProps) {
  const group = groupOf(agent.status);
  const ended = group === 'failed' || group === 'stopped';
  const last = ended ? agent.outcome || agent.action : agent.action;
  return (
    <RowButton agent={agent} selected={selected} onSelect={onSelect} className={group === 'running' ? 'py-2.5' : 'py-2'}>
      <span className="flex items-center gap-2">
        <StatusDot color={GROUP_TONE[group]} glow={group === 'running'} className="flex-none" />
        <span className="min-w-0 truncate font-mono text-xs font-semibold text-text">{agent.name}</span>
        <Meta agent={agent} now={now} />
      </span>
      {agent.objective ? (
        <span className={cn('mt-1 pl-4 text-text', group === 'running' ? 'line-clamp-2' : 'line-clamp-1')}>{agent.objective}</span>
      ) : null}
      {last ? (
        <span
          className={cn(
            'mt-1 block truncate pl-4 text-[11px]',
            group === 'failed' ? 'text-crit' : 'text-muted',
            !ended && 'font-mono',
          )}
        >
          {last}
        </span>
      ) : null}
      <UsageLine agent={agent} />
    </RowButton>
  );
}

function CompactRow({ agent, now, selected, onSelect, showStatus = false }: RowProps & { showStatus?: boolean }) {
  const group = groupOf(agent.status);
  const text = agent.objective || agent.action;
  const tokens = agentTokens(agent);
  return (
    <RowButton agent={agent} selected={selected} onSelect={onSelect} className="py-1.5 phone:py-2.5">
      <span className="flex items-center gap-2" data-tip={agent.outcome || undefined}>
        <StatusDot color={GROUP_TONE[group]} className="flex-none" />
        {showStatus ? (
          <span
            className={cn(
              'w-[48px] flex-none font-mono text-[10px]',
              group === 'failed' ? 'font-semibold text-crit' : 'text-faint',
            )}
          >
            {GROUP_LABEL[group]}
          </span>
        ) : null}
        <span className="w-[104px] flex-none truncate @lg:w-[132px] font-mono text-[11px] text-muted">{agent.name}</span>
        <span className="min-w-0 flex-1 truncate text-[11px] text-faint">{text}</span>
        <span className="flex flex-none gap-2 font-mono text-[10.5px] tabular-nums text-faint">
          <span className="hidden text-right text-muted @lg:inline @lg:w-[68px]">{findingsText(agent)}</span>
          <span className="hidden w-[56px] text-right @2xl:inline">{callsText(agent)}</span>
          {hasContext(agent) ? <ContextUse agent={agent} className="hidden w-[76px] @xl:inline-flex" /> : null}
          {tokens ? <span className="w-[38px] text-right">{fmtShort(tokens)}</span> : null}
          {agent.costUsd ? <span className="w-[40px] text-right">{fmtCost(agent.costUsd)}</span> : null}
          <span className="w-[48px] text-right">{duration(agent, now)}</span>
        </span>
      </span>
    </RowButton>
  );
}

function GroupHeading({ group, count, open, onToggle }: { group: AgentGroup; count: number; open: boolean; onToggle?: () => void }) {
  const className = 'flex w-full items-center gap-1.5 bg-bg2 px-3 py-1.5 text-left text-[11px] font-medium text-muted';
  const text = (
    <>
      {GROUP_LABEL[group]}
      <span className="font-mono text-[10.5px] font-normal tabular-nums text-faint">{count}</span>
    </>
  );
  return (
    <h3 className="sticky top-0 z-10 border-b border-border">
      {onToggle ? (
        <button type="button" aria-expanded={open} onClick={onToggle} className={cn(className, '-outline-offset-2 hover:text-text phone:py-2.5')}>
          {text}
          <Icon name={open ? 'chevronDown' : 'chevronRight'} size={12} className="ml-auto text-faint" />
        </button>
      ) : (
        <div className={className}>{text}</div>
      )}
    </h3>
  );
}

export function AgentList({
  root,
  agents,
  filtered,
  sort,
  now,
  doneOpen,
  onDoneOpen,
  selectedId,
  onSelect,
}: {
  root: Agent | null;
  agents: Agent[];
  filtered: boolean;
  sort: AgentSort;
  now: number;
  doneOpen: boolean;
  onDoneOpen: (open: boolean) => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="@container min-h-0 flex-1 overflow-auto">
      {root ? (
        <RowButton agent={root} selected={selectedId === root.id} onSelect={onSelect} className="py-2">
          <span className="flex items-center gap-2">
            <StatusDot color={GROUP_TONE[groupOf(root.status)]} className="flex-none" />
            <span className="min-w-0 truncate font-mono text-xs font-semibold text-text">{root.name}</span>
            <Meta agent={root} now={now} />
          </span>
          {root.action ? <span className="mt-1 block truncate pl-4 text-[11px] text-muted">{root.action}</span> : null}
          <UsageLine agent={root} />
        </RowButton>
      ) : null}
      {sort !== 'status'
        ? sortAgents(agents, sort).map((a) => (
            <CompactRow key={a.id} agent={a} now={now} selected={selectedId === a.id} onSelect={onSelect} showStatus />
          ))
        : null}
      {(sort === 'status' ? AGENT_GROUPS : []).map((group) => {
        const members = agents
          .filter((a) => groupOf(a.status) === group)
          .sort(group === 'running' || group === 'waiting' ? byStart : byLatestFinish);
        if (!members.length) return null;
        const collapsible = group === 'done' && !filtered && members.length > COLLAPSE_DONE_ABOVE;
        const open = !collapsible || doneOpen;
        const Row = group === 'done' ? CompactRow : OpenRow;
        return (
          <section key={group} aria-label={`${GROUP_LABEL[group]} agents`}>
            <GroupHeading group={group} count={members.length} open={open} onToggle={collapsible ? () => onDoneOpen(!doneOpen) : undefined} />
            {open
              ? members.map((a) => <Row key={a.id} agent={a} now={now} selected={selectedId === a.id} onSelect={onSelect} />)
              : null}
          </section>
        );
      })}
      {agents.length === 0 ? (
        <div className="h-32">
          <Empty>{filtered ? 'No agents match the filter.' : 'The orchestrator has not delegated any work yet.'}</Empty>
        </div>
      ) : null}
    </div>
  );
}
