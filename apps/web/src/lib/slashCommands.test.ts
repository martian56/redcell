import { describe, expect, it } from 'vitest';
import type { Skill } from '@redcell/api-client';
import {
  filterSlashItems,
  playbookItems,
  playbookSlug,
  playbooksForKind,
  rankByName,
  removeToken,
  slashToken,
  type SlashItem,
} from './slashCommands';

function skill(name: string, kinds: Skill['kinds'] = [], enabled = true): Skill {
  return {
    name,
    description: `${name} description`,
    kinds,
    keywords: [],
    source: 'builtin',
    enabled,
    overridesBuiltin: false,
    customized: false,
  };
}

describe('slashToken', () => {
  it('opens on a slash at the start of the message', () => {
    expect(slashToken('/', 1)).toEqual({ start: 0, end: 1, query: '' });
    expect(slashToken('/sto', 4)).toEqual({ start: 0, end: 4, query: 'sto' });
  });

  it('opens at the start of a later line, after leading whitespace', () => {
    const text = 'first line\n  /res';
    expect(slashToken(text, text.length)).toEqual({ start: 13, end: 17, query: 'res' });
  });

  it('ignores a slash in the middle of a sentence or a URL', () => {
    expect(slashToken('try /stop', 9)).toBeNull();
    expect(slashToken('see https://t/a', 15)).toBeNull();
    expect(slashToken('a/b', 3)).toBeNull();
  });

  it('ignores a path such as /etc/passwd', () => {
    expect(slashToken('/etc/passwd', 11)).toBeNull();
    expect(slashToken('/etc/passwd', 4)).toBeNull();
  });

  it('closes once the token is followed by a space', () => {
    expect(slashToken('/stop now', 9)).toBeNull();
  });

  it('covers the rest of the word when the caret sits inside it', () => {
    expect(slashToken('/stop', 2)).toEqual({ start: 0, end: 5, query: 's' });
  });
});

describe('removeToken', () => {
  it('drops the token and the space after it', () => {
    expect(removeToken('/sql  then this', { start: 0, end: 4, query: 'sql' })).toBe('then this');
    expect(removeToken('one\n/x', { start: 4, end: 6, query: 'x' })).toBe('one\n');
  });
});

describe('playbooks', () => {
  it('slugs playbook names', () => {
    expect(playbookSlug('SQL injection testing')).toBe('sql-injection-testing');
    expect(playbookSlug('  File upload & path traversal! ')).toBe('file-upload-path-traversal');
  });

  it('keeps enabled playbooks that apply to the session kind', () => {
    const all = [
      skill('Web application reconnaissance', ['network', 'general']),
      skill('Secrets in source', ['code']),
      skill('Anything goes'),
      skill('Turned off', ['general'], false),
    ];
    expect(playbooksForKind(all, 'general').map((s) => s.name)).toEqual([
      'Web application reconnaissance',
      'Anything goes',
    ]);
    expect(playbooksForKind(all, 'code').map((s) => s.name)).toEqual(['Secrets in source', 'Anything goes']);
    expect(playbooksForKind(all, undefined).map((s) => s.name)).toEqual(['Anything goes']);
    expect(playbooksForKind(undefined, 'general')).toEqual([]);
  });

  it('turns playbooks into items once per slug', () => {
    const items = playbookItems([skill('SQL injection testing'), skill('SQL Injection Testing')]);
    expect(items).toEqual([
      {
        id: 'playbook:SQL injection testing',
        name: 'sql-injection-testing',
        description: 'SQL injection testing description',
        group: 'Playbooks',
      },
    ]);
  });
});

describe('filtering', () => {
  const items: SlashItem[] = [
    { id: 'c1', name: 'stop', description: '', group: 'Commands' },
    { id: 'c2', name: 'resume', description: '', group: 'Commands' },
    { id: 'c3', name: 'new-run', description: '', group: 'Commands' },
    { id: 'p1', name: 'cross-site-scripting-testing', description: '', group: 'Playbooks' },
    { id: 'p2', name: 'sql-injection-testing', description: '', group: 'Playbooks' },
  ];

  it('puts prefix matches before substring matches', () => {
    expect(rankByName(items, 'r').map((i) => i.name)).toEqual([
      'resume',
      'new-run',
      'cross-site-scripting-testing',
    ]);
  });

  it('keeps every item for an empty query', () => {
    expect(filterSlashItems(items, '')).toHaveLength(items.length);
  });

  it('groups playbooks before commands and ranks inside each group', () => {
    expect(filterSlashItems(items, 's').map((i) => i.name)).toEqual([
      'sql-injection-testing',
      'cross-site-scripting-testing',
      'stop',
      'resume',
    ]);
  });

  it('is case insensitive and returns nothing when nothing matches', () => {
    expect(filterSlashItems(items, 'SQL').map((i) => i.name)).toEqual(['sql-injection-testing']);
    expect(filterSlashItems(items, 'zzz')).toEqual([]);
  });
});
