import type { SessionKind, Skill } from '@redcell/api-client';
import { errorDetail, errorStatus } from './errors';

export const PLAYBOOK_KINDS: { value: SessionKind; label: string }[] = [
  { value: 'general', label: 'General' },
  { value: 'network', label: 'Network' },
  { value: 'osint', label: 'OSINT' },
  { value: 'mobile', label: 'Mobile' },
  { value: 'code', label: 'Code scan' },
];

export function kindLabel(kind: string): string {
  return PLAYBOOK_KINDS.find((k) => k.value === kind)?.label ?? kind;
}

export function kindsLabel(kinds: string[]): string {
  return kinds.length ? kinds.map(kindLabel).join(', ') : 'All kinds';
}

export function sourceLabel(skill: Pick<Skill, 'source' | 'overridesBuiltin' | 'pluginName'>): string {
  if (skill.overridesBuiltin || skill.source === 'builtin') return 'Built in';
  if (skill.source === 'directory') return 'From the skills folder';
  if (skill.source === 'plugin') return `Plugin: ${skill.pluginName ?? 'unknown'}`;
  return 'Custom';
}

export type RemoveAction = 'delete' | 'reset' | null;

export function removeAction(skill: Pick<Skill, 'source' | 'overridesBuiltin' | 'customized'>): RemoveAction {
  if ((skill.source === 'custom' || skill.source === 'plugin') && !skill.overridesBuiltin) return 'delete';
  return skill.customized ? 'reset' : null;
}

const FRONTMATTER = /^\uFEFF?---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/;

export function stripFrontmatter(text: string): string {
  return text.replace(FRONTMATTER, '').replace(/^\s+/, '');
}

export function frontmatterName(text: string): string | null {
  const block = FRONTMATTER.exec(text)?.[1];
  if (block == null) return null;
  const line = /^name[ \t]*:[ \t]*(.*)$/im.exec(block);
  if (!line) return null;
  return (line[1] ?? '').trim().replace(/^(['"])(.*)\1$/, '$2');
}

export function withFrontmatterName(text: string, name: string): string {
  const match = FRONTMATTER.exec(text);
  if (!match) return text;
  const block = match[1] ?? '';
  const nextBlock = /^name[ \t]*:.*$/im.test(block)
    ? block.replace(/^name[ \t]*:.*$/im, () => `name: ${name}`)
    : [`name: ${name}`, block].filter(Boolean).join('\n');
  return `---\n${nextBlock}\n---\n${text.slice(match[0].length)}`;
}

export function starterPlaybook(name: string): string {
  return [
    '---',
    `name: ${name}`,
    'description: One line on what this playbook helps the agent do.',
    'kinds: [network, general]',
    'keywords: [first keyword, second keyword]',
    '---',
    '',
    '## When to use',
    '',
    'Describe the situation where this technique applies.',
    '',
    '## Steps',
    '',
    '1. Start with the least intrusive check.',
    '2. Confirm what you found before going further.',
    '',
    '## What to record',
    '',
    'Say what counts as a finding and what evidence to keep.',
    '',
  ].join('\n');
}

export function playbookErrorMessage(err: unknown, fallback: string): string {
  const detail = errorDetail(err);
  if (detail) return detail.charAt(0).toUpperCase() + detail.slice(1);
  if (errorStatus(err) === 422) {
    const rest = /^\d{3}\s+(.+)$/.exec(err instanceof Error ? err.message : '')?.[1];
    if (rest && !/ on \//.test(rest)) return rest.charAt(0).toUpperCase() + rest.slice(1);
  }
  return fallback;
}
