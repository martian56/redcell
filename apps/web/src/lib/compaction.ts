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

export interface CompactionReply {
  id: string;
  runId: string;
  ts: string;
  asked?: string;
  skipped?: string;
}

export type ChatCompaction = CompactionNote | CompactionReply;

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function parseState(text: string): { agent: string; asked?: string; skipped?: string } | null {
  try {
    const raw = JSON.parse(text) as Record<string, unknown> | null;
    const agent = String(raw?.agent ?? '');
    if (raw?.state === 'requested') return { agent, asked: String(raw.focus ?? '') };
    if (raw?.state === 'skipped') return { agent, skipped: sentence(String(raw.text ?? 'nothing was compacted')) };
  } catch {
    return null;
  }
  return null;
}

export function parseChatCompaction(e: EventMsg): ChatCompaction | null {
  if (e.type !== 'compaction') return null;
  const state = parseState(e.text);
  if (!state) return parseMainCompaction(e);
  const { agent, ...reply } = state;
  return MAIN_AGENTS.has(agent) ? { id: e.id, runId: e.runId, ts: e.ts, ...reply } : null;
}

export function parseCompaction(e: EventMsg): CompactionNote | null {
  if (e.type !== 'compaction') return null;
  const parsed = parseText(e.text);
  return parsed && { ...parsed, agent: parsed.agent || e.source, runId: e.runId, ts: e.ts };
}

export function parseMainCompaction(e: EventMsg): CompactionNote | null {
  const note = parseCompaction(e);
  return note && (note.method !== 'clip' || note.trigger === 'manual') && MAIN_AGENTS.has(note.agent) ? note : null;
}

export function compactionLine(note: Pick<CompactionNote, 'before' | 'after' | 'method'>): string {
  const what = note.method === 'clip' ? 'Old tool output shortened' : 'Context compacted';
  return `${what}: ${fmtShort(note.before)} to ${fmtShort(note.after)} tokens`;
}

export function compactionEventLine(text: string): string {
  const state = parseState(text);
  if (state?.skipped) return state.skipped;
  if (state) return state.asked ? `Asked to compact the context and keep: ${state.asked}` : 'Asked to compact the context';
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
