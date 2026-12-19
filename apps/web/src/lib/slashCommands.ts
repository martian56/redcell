import type { SessionKind, Skill } from '@redcell/api-client';

export interface SlashToken {
  start: number;
  end: number;
  query: string;
}

export type SlashGroup = 'Commands' | 'Playbooks';

export interface SlashItem {
  id: string;
  name: string;
  description: string;
  group: SlashGroup;
}

export const MAX_PLAYBOOKS_PER_MESSAGE = 8;

export const SLASH_GROUPS: SlashGroup[] = ['Playbooks', 'Commands'];

export function slashToken(text: string, caret: number): SlashToken | null {
  const at = Math.max(0, Math.min(caret, text.length));
  const lineStart = text.lastIndexOf('\n', at - 1) + 1;
  const match = /^[ \t]*\/([^\s/]*)$/.exec(text.slice(lineStart, at));
  if (!match) return null;
  const rest = /^\S*/.exec(text.slice(at))?.[0] ?? '';
  if (rest.includes('/')) return null;
  const query = match[1] ?? '';
  return { start: at - query.length - 1, end: at + rest.length, query };
}

export function playbookSlug(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

export function playbooksForKind(skills: Skill[] | undefined, kind: SessionKind | undefined): Skill[] {
  return (skills ?? []).filter(
    (s) => s.enabled && (s.kinds.length === 0 || (kind !== undefined && s.kinds.includes(kind))),
  );
}

export function playbookItems(skills: Skill[]): SlashItem[] {
  const seen = new Set<string>();
  const out: SlashItem[] = [];
  for (const s of skills) {
    const slug = playbookSlug(s.name);
    if (!slug || seen.has(slug)) continue;
    seen.add(slug);
    out.push({ id: `playbook:${s.name}`, name: slug, description: s.description, group: 'Playbooks' });
  }
  return out;
}

export function rankByName<T extends { name: string }>(items: T[], query: string): T[] {
  const q = query.toLowerCase();
  if (!q) return items;
  const prefix: T[] = [];
  const inner: T[] = [];
  for (const it of items) {
    const name = it.name.toLowerCase();
    if (name.startsWith(q)) prefix.push(it);
    else if (name.includes(q)) inner.push(it);
  }
  return [...prefix, ...inner];
}

export function filterSlashItems<T extends SlashItem>(items: T[], query: string): T[] {
  return SLASH_GROUPS.flatMap((g) => rankByName(items.filter((it) => it.group === g), query));
}

export function removeToken(text: string, token: SlashToken): string {
  const after = text.slice(token.end).replace(/^[ \t]+/, '');
  return text.slice(0, token.start) + after;
}
