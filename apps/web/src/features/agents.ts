import type { Agent, AgentStatus } from '@redcell/api-client';

export type AgentGroup = 'running' | 'waiting' | 'failed' | 'done' | 'stopped';

export const AGENT_GROUPS: AgentGroup[] = ['running', 'waiting', 'failed', 'done', 'stopped'];

export const GROUP_LABEL: Record<AgentGroup, string> = {
  running: 'Running',
  waiting: 'Waiting',
  failed: 'Failed',
  done: 'Done',
  stopped: 'Stopped',
};

export const GROUP_TONE: Record<AgentGroup, string> = {
  running: 'var(--color-accent)',
  waiting: 'var(--color-med)',
  failed: 'var(--color-crit)',
  done: 'var(--color-live)',
  stopped: 'var(--color-faint)',
};

export function groupOf(status: AgentStatus): AgentGroup {
  return status === 'idle' ? 'stopped' : status;
}

export function isActive(agent: Agent): boolean {
  return agent.status === 'running' || agent.status === 'waiting';
}

export function splitAgents(nodes: Agent[]): { root: Agent | null; executors: Agent[] } {
  const root = nodes.find((n) => n.role === 'root') ?? null;
  return { root, executors: nodes.filter((n) => n !== root) };
}

export function countByGroup(agents: Agent[]): Record<AgentGroup, number> {
  const counts: Record<AgentGroup, number> = { running: 0, waiting: 0, failed: 0, done: 0, stopped: 0 };
  agents.forEach((a) => {
    counts[groupOf(a.status)] += 1;
  });
  return counts;
}

export function filterAgents(agents: Agent[], groups: AgentGroup[], q: string): Agent[] {
  const needle = q.trim().toLowerCase();
  return agents.filter((a) => {
    if (groups.length && !groups.includes(groupOf(a.status))) return false;
    return !needle || [a.name, a.objective ?? '', a.action].join('\n').toLowerCase().includes(needle);
  });
}

export function timeOf(iso: string | null | undefined): number | null {
  const ms = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(ms) ? null : ms;
}

export function agentSeconds(agent: Agent, now: number): number | null {
  const start = timeOf(agent.startedAt);
  if (start === null) return null;
  const end = timeOf(agent.finishedAt) ?? (isActive(agent) ? now : null);
  return end === null ? null : Math.max(0, Math.floor((end - start) / 1000));
}

export function byStart(a: Agent, b: Agent): number {
  const x = timeOf(a.startedAt) ?? -Infinity;
  const y = timeOf(b.startedAt) ?? -Infinity;
  if (x !== y) return x < y ? -1 : 1;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

export function byLatestFinish(a: Agent, b: Agent): number {
  const x = timeOf(a.finishedAt) ?? -Infinity;
  const y = timeOf(b.finishedAt) ?? -Infinity;
  if (x !== y) return x > y ? -1 : 1;
  return byStart(a, b);
}

export function findingsText(agent: Agent): string {
  const n = agent.findingsCount ?? 0;
  return n ? `${n} finding${n === 1 ? '' : 's'}` : '';
}

export function callsText(agent: Agent): string {
  return `${agent.calls} call${agent.calls === 1 ? '' : 's'}`;
}
