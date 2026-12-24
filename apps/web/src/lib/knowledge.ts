import type { EventMsg, KnowledgeUseEntry } from '@redcell/api-client';

export const KNOWLEDGE_ORIGINS = ['learned', 'imported', 'operator'] as const;
export type KnowledgeOrigin = (typeof KNOWLEDGE_ORIGINS)[number];

export interface KnowledgeUse {
  id: string;
  runId: string;
  ts: string;
  objective: string;
  entries: KnowledgeUseEntry[];
}

export function knowledgeOrigin(source: string | null | undefined): KnowledgeOrigin {
  if (!source) return 'operator';
  return source === 'run' ? 'learned' : 'imported';
}

export function originLabel(source: string | null | undefined): string {
  const origin = knowledgeOrigin(source);
  if (origin === 'learned') return 'Learned from a run';
  return origin === 'imported' ? `Imported from ${source}` : 'Written by the operator';
}

export function knowledgeEntryPath(id: string): string {
  return `/knowledge?tab=knowledge&entry=${encodeURIComponent(id)}`;
}

function parseText(text: string): { objective: string; entries: KnowledgeUseEntry[] } | null {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    return null;
  }
  if (!raw || typeof raw !== 'object') return null;
  const { objective, entries } = raw as { objective?: unknown; entries?: unknown };
  if (!Array.isArray(entries)) return null;
  const parsed: KnowledgeUseEntry[] = [];
  for (const item of entries) {
    if (!item || typeof item !== 'object') continue;
    const e = item as Partial<Record<keyof KnowledgeUseEntry, unknown>>;
    if (typeof e.id !== 'string' || typeof e.text !== 'string') continue;
    parsed.push({
      id: e.id,
      text: e.text,
      category: typeof e.category === 'string' ? e.category : 'general',
      source: typeof e.source === 'string' ? e.source : null,
    });
  }
  if (!parsed.length) return null;
  return { objective: typeof objective === 'string' ? objective : '', entries: parsed };
}

export function parseKnowledgeUse(e: EventMsg): KnowledgeUse | null {
  if (e.type !== 'knowledge') return null;
  const parsed = parseText(e.text);
  return parsed && { id: e.id, runId: e.runId, ts: e.ts, ...parsed };
}

export function usedLabel(count: number): string {
  return `Used ${count} knowledge ${count === 1 ? 'entry' : 'entries'}`;
}

export function knowledgeEventLine(text: string): string {
  const parsed = parseText(text);
  if (!parsed) return 'Used the knowledge base';
  const label = usedLabel(parsed.entries.length);
  return parsed.objective ? `${label} for: ${parsed.objective}` : label;
}

export function uniqueEntries(uses: KnowledgeUse[]): KnowledgeUseEntry[] {
  const byId = new Map<string, KnowledgeUseEntry>();
  for (const use of uses) for (const e of use.entries) if (!byId.has(e.id)) byId.set(e.id, e);
  return [...byId.values()];
}
