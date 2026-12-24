import type { Agent, AgentUsage, RunContext } from '@redcell/api-client';
import { fmtShort } from '@/lib/format';

export type AgentSort = 'status' | 'tokens' | 'cost' | 'context';

export const AGENT_SORTS: AgentSort[] = ['status', 'tokens', 'cost', 'context'];

type ContextUse = Pick<Agent, 'contextTokens' | 'contextWindow' | 'contextEstimated'>;

export function hasContext(use: ContextUse | null | undefined): boolean {
  return !!use && typeof use.contextTokens === 'number' && use.contextTokens > 0;
}

export function contextShare(use: ContextUse): number | null {
  if (!hasContext(use) || !use.contextWindow) return null;
  return Math.min(1, use.contextTokens! / use.contextWindow);
}

export function sharePercent(use: ContextUse): number | null {
  const share = contextShare(use);
  return share === null ? null : Math.max(1, Math.round(share * 100));
}

export function contextShort(use: ContextUse): string {
  if (!hasContext(use)) return '';
  const percent = sharePercent(use);
  return percent === null ? fmtShort(use.contextTokens!) : `${percent}%`;
}

export function contextText(use: ContextUse): string {
  if (!hasContext(use)) return 'Nothing in the context yet';
  const used = `${use.contextEstimated ? 'About ' : ''}${fmtShort(use.contextTokens!)}`;
  return use.contextWindow ? `${used} of ${fmtShort(use.contextWindow)} tokens` : `${used} tokens`;
}

export type ContextTone = 'normal' | 'near' | 'full';

export function contextTone(use: ContextUse, compactAt?: number | null): ContextTone {
  if (!hasContext(use)) return 'normal';
  const tokens = use.contextTokens!;
  if (use.contextWindow && tokens >= use.contextWindow * 0.95) return 'full';
  const limit = compactAt ?? (use.contextWindow ? use.contextWindow * 0.8 : null);
  return limit && tokens >= limit * 0.9 ? 'near' : 'normal';
}

export const TONE_COLOR: Record<ContextTone, string> = {
  normal: 'var(--color-muted)',
  near: 'var(--color-med)',
  full: 'var(--color-crit)',
};

export function nextCompaction(context: Pick<RunContext, 'autoCompact' | 'compactAtTokens'>): string {
  if (!context.autoCompact) return 'Automatic compaction is off';
  if (!context.compactAtTokens) return 'Compacts when the model says it is full';
  return `Compacts by itself at ${fmtShort(context.compactAtTokens)}`;
}

export function timesCompacted(count: number): string {
  if (count === 0) return 'Not compacted yet';
  return count === 1 ? 'Compacted once' : `Compacted ${count} times`;
}

export function agentTokens(agent: Pick<Agent, 'inputTokens' | 'outputTokens'>): number {
  return (agent.inputTokens ?? 0) + (agent.outputTokens ?? 0);
}

export function sortAgents(agents: Agent[], sort: Exclude<AgentSort, 'status'>): Agent[] {
  const value = (a: Agent): number => {
    if (sort === 'tokens') return agentTokens(a);
    if (sort === 'cost') return a.costUsd ?? 0;
    return contextShare(a) ?? -1;
  };
  return [...agents].sort((a, b) => value(b) - value(a) || agentTokens(b) - agentTokens(a) || (a.id < b.id ? -1 : 1));
}

export function withUsage(agent: Agent, usage: AgentUsage): Agent {
  return { ...agent, ...usage, name: agent.name, runId: agent.runId };
}

export interface SpendPart {
  key: 'main' | 'agents' | 'helpers';
  label: string;
  tokens: number;
  cost: number;
}

export function spendParts(
  root: Agent | null,
  executors: Agent[],
  run: { tokens: number; costUsd: number } | null | undefined,
): SpendPart[] {
  const total = (list: Agent[]) => ({
    tokens: list.reduce((n, a) => n + agentTokens(a), 0),
    cost: list.reduce((n, a) => n + (a.costUsd ?? 0), 0),
  });
  const main = total(root ? [root] : []);
  const subs = total(executors);
  if (!main.tokens && !subs.tokens) return [];
  const parts: SpendPart[] = [
    { key: 'main', label: root?.name === 'planner' ? 'Planner' : 'Orchestrator', ...main },
    { key: 'agents', label: 'Sub-agents', ...subs },
    {
      key: 'helpers',
      label: 'Other calls',
      tokens: Math.max(0, (run?.tokens ?? 0) - main.tokens - subs.tokens),
      cost: Math.max(0, (run?.costUsd ?? 0) - main.cost - subs.cost),
    },
  ];
  return parts.filter((p) => p.tokens > 0 && (p.key !== 'helpers' || p.tokens >= 1000 || p.cost >= 0.01));
}
