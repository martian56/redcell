import type { EventMsg, PlanTask, PlanTaskStatus } from '@redcell/api-client';
import { compactionEventLine } from './compaction';
import { knowledgeEventLine } from './knowledge';

const STATUSES: PlanTaskStatus[] = ['pending', 'in_progress', 'done', 'dropped'];

export interface PlanCounts {
  total: number;
  done: number;
  inProgress: number;
  dropped: number;
}

export function planCounts(tasks: PlanTask[]): PlanCounts {
  const done = tasks.filter((t) => t.status === 'done').length;
  const inProgress = tasks.filter((t) => t.status === 'in_progress').length;
  const dropped = tasks.filter((t) => t.status === 'dropped').length;
  return { total: tasks.length - dropped, done, inProgress, dropped };
}

export function planSummary(tasks: PlanTask[]): string {
  const c = planCounts(tasks);
  const parts = [`${c.done} of ${c.total} done`];
  if (c.inProgress) parts.push(`${c.inProgress} in progress`);
  if (c.dropped) parts.push(`${c.dropped} dropped`);
  return parts.join(', ');
}

export function parsePlan(text: string): PlanTask[] | null {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return null;
  }
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    const obj = raw as { tasks?: unknown; plan?: unknown };
    raw = obj.tasks ?? obj.plan;
  }
  if (!Array.isArray(raw)) return null;
  const tasks: PlanTask[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') return null;
    const t = item as Partial<PlanTask>;
    if (typeof t.status !== 'string' || !STATUSES.includes(t.status)) return null;
    tasks.push({ id: String(t.id ?? tasks.length), title: String(t.title ?? ''), status: t.status, note: t.note ?? null });
  }
  return tasks;
}

export function planEventLine(text: string): string {
  const tasks = parsePlan(text);
  if (!tasks || tasks.length === 0) return 'Plan updated';
  return `Plan updated: ${planSummary(tasks)}`;
}

export function isFeedEvent(e: Pick<EventMsg, 'type'>): boolean {
  return e.type !== 'panel_hint';
}

export function eventText(e: Pick<EventMsg, 'type' | 'text'>): string {
  if (e.type === 'knowledge') return knowledgeEventLine(e.text);
  if (e.type === 'compaction') return compactionEventLine(e.text);
  return e.type === 'plan' ? planEventLine(e.text) : e.text;
}
