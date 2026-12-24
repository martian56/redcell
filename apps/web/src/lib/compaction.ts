import type { CompactionMethod, CompactionTrigger, ContextCompaction, EventMsg } from '@redcell/api-client';
import { fmtShort } from './format';

export interface CompactionNote {
  id: string;
  runId: string;
  ts: string;
  agent: string;
  before: number;
  after: number;
  trigger: CompactionTrigger;
  method: CompactionMethod;
}

const MAIN_AGENTS = new Set(['orchestrator', 'planner']);
const TRIGGERS: CompactionTrigger[] = ['auto', 'manual', 'overflow'];
const METHODS: CompactionMethod[] = ['summary', 'clip', 'facts'];

function parseText(text: string): Omit<CompactionNote, 'runId' | 'ts'> | null {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return null;
  }
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.id !== 'string' || typeof r.before !== 'number' || typeof r.after !== 'number') return null;
  return {
    id: r.id,
    agent: typeof r.agent === 'string' ? r.agent : '',
    before: r.before,
    after: r.after,
    trigger: TRIGGERS.find((t) => t === r.trigger) ?? 'auto',
    method: METHODS.find((m) => m === r.method) ?? 'summary',
  };
}

export function parseCompaction(e: EventMsg): CompactionNote | null {
  if (e.type !== 'compaction') return null;
  const parsed = parseText(e.text);
  return parsed && { ...parsed, agent: parsed.agent || e.source, runId: e.runId, ts: e.ts };
}

export function parseMainCompaction(e: EventMsg): CompactionNote | null {
  const note = parseCompaction(e);
  return note && note.method !== 'clip' && MAIN_AGENTS.has(note.agent) ? note : null;
}

export function compactionLine(note: Pick<CompactionNote, 'before' | 'after' | 'method'>): string {
  const what = note.method === 'clip' ? 'Old tool output shortened' : 'Context compacted';
  return `${what}: ${fmtShort(note.before)} to ${fmtShort(note.after)} tokens`;
}

export function compactionEventLine(text: string): string {
  const parsed = parseText(text);
  return parsed ? compactionLine(parsed) : 'Context compacted';
}

export function compactionReason(c: Pick<ContextCompaction, 'trigger'>): string {
  if (c.trigger === 'manual') return 'You asked for it';
  if (c.trigger === 'overflow') return 'The model refused a prompt that was too long';
  return 'The context was nearly full';
}

export function compactCommand(text: string): { focus: string } | null {
  const match = /^\/compact(?:\s+([\s\S]*))?$/i.exec(text.trim());
  return match ? { focus: (match[1] ?? '').trim() } : null;
}
