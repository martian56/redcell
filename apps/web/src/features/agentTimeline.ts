import type { Agent, Decision, EventMsg } from '@redcell/api-client';
import { isActive, timeOf } from './agents';

export type TimelineRow =
  | { kind: 'step'; id: string; ts: string; step: Decision }
  | { kind: 'event'; id: string; ts: string; event: EventMsg };

const SLACK_MS = 3000;
const COMMAND_TOOLS = new Set(['run_command', 'shell_exec']);
const HIDDEN_ARGS = new Set(['rationale', 'objective_id']);

function parseArgs(args: string): Record<string, unknown> | null {
  try {
    const raw: unknown = JSON.parse(args);
    return raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function plain(value: unknown): string {
  if (typeof value === 'string') return value;
  return value === null || value === undefined ? '' : JSON.stringify(value);
}

export function stepTitle(step: Pick<Decision, 'tool' | 'args'>): string {
  const args = parseArgs(step.args);
  if (!args) return [step.tool, step.args].filter(Boolean).join(' ');
  if (COMMAND_TOOLS.has(step.tool) && args.command) return `$ ${plain(args.command)}`;
  if (step.tool === 'report') return 'report';
  const shown = Object.entries(args)
    .filter(([key]) => !HIDDEN_ARGS.has(key))
    .map(([, value]) => plain(value))
    .filter(Boolean);
  return [step.tool, ...shown].join(' ');
}

const squash = (text: string) => text.replace(/\s+/g, ' ').trim();

export function buildTimeline(agent: Agent, steps: Decision[], events: EventMsg[]): TimelineRow[] {
  const whole = agent.role === 'root';
  const from = whole ? null : timeOf(agent.startedAt);
  const to = whole || isActive(agent) ? null : timeOf(agent.finishedAt);
  const mine = (agentId: string | null | undefined, name: string, ts: string) => {
    if (agentId) return agentId === agent.id;
    if (name !== agent.name) return false;
    const at = Date.parse(ts);
    return (from === null || at >= from - SLACK_MS) && (to === null || at <= to + SLACK_MS);
  };
  const own = steps.filter((s) => mine(s.agentId, s.agent, s.ts));
  const reasons = new Set(own.map((s) => squash(s.rationale)));
  const oldest = own.length ? Math.min(...own.map((s) => Date.parse(s.ts))) : null;
  const shown = events.filter((e) => {
    if (!mine(e.agentId, e.source, e.ts) || e.type === 'panel_hint') return false;
    if (oldest === null || Date.parse(e.ts) < oldest - SLACK_MS) return true;
    if (e.type === 'tool') return false;
    return e.type !== 'thought' || !reasons.has(squash(e.text));
  });
  const rows: TimelineRow[] = [
    ...own.map((step) => ({ kind: 'step' as const, id: step.id, ts: step.ts, step })),
    ...shown.map((event) => ({ kind: 'event' as const, id: event.id, ts: event.ts, event })),
  ];
  return rows.sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
}
