import type { PluginSkillPreview } from '@redcell/api-client';
import { describe, expect, it } from 'vitest';
import {
  capitalize,
  countLabel,
  installable,
  kindPrefix,
  leftOutText,
  pluginSourceLabel,
  pluginVersion,
  shortCommit,
  sizeLabel,
} from './plugins';

function makeSkill(overrides: Partial<PluginSkillPreview> = {}): PluginSkillPreview {
  return {
    name: 'recon',
    path: 'skills/recon/SKILL.md',
    kind: 'skill',
    description: 'Reconnaissance steps',
    size: 512,
    valid: true,
    collides: false,
    reason: null,
    extraFiles: 0,
    body: '# Recon',
    ...overrides,
  };
}

describe('plugin labels', () => {
  it('formats zip and repo sources', () => {
    expect(pluginSourceLabel('zip:bundle.zip')).toBe('Zip: bundle.zip');
    expect(pluginSourceLabel('martian56/redcell-skills')).toBe('martian56/redcell-skills');
  });

  it('describes files that were not imported', () => {
    expect(leftOutText([])).toBe('');
    expect(leftOutText([{ kind: 'hooks', count: 1 }])).toBe('1 file not imported: 1 hook file');
    expect(
      leftOutText([
        { kind: 'hooks', count: 3 },
        { kind: 'mcp', count: 1 },
      ]),
    ).toBe('4 files not imported: 3 hook files, 1 MCP server file');
    expect(
      leftOutText([
        { kind: 'agents', count: 2 },
        { kind: 'scripts', count: 1 },
        { kind: 'binaries', count: 2 },
        { kind: 'other', count: 1 },
      ]),
    ).toBe('6 files not imported: 2 agent definitions, 1 script, 2 binaries, 1 other file');
  });

  it('prefixes non-skill preview kinds', () => {
    expect(kindPrefix(makeSkill({ kind: 'skill' }))).toBe('');
    expect(kindPrefix(makeSkill({ kind: 'command' }))).toBe('Slash command, ');
    expect(kindPrefix(makeSkill({ kind: 'rule' }))).toBe('Rule, ');
    expect(kindPrefix(makeSkill({ kind: 'context' }))).toBe('Context file, ');
  });

  it('shortens commits and chooses the version label', () => {
    expect(shortCommit('sha256:0123456789ab')).toBe('0123456');
    expect(shortCommit('abcdef123456')).toBe('abcdef1');
    expect(pluginVersion({ version: '1.2.0', commit: 'sha256:0123456789ab' })).toBe('1.2.0');
    expect(pluginVersion({ version: '', commit: 'sha256:0123456789ab' })).toBe('0123456');
  });

  it('formats sizes, counts, and capitalized text', () => {
    expect(sizeLabel(1023)).toBe('1023 B');
    expect(sizeLabel(1024)).toBe('1 KB');
    expect(sizeLabel(1536)).toBe('2 KB');
    expect(countLabel(1, 'file')).toBe('1 file');
    expect(countLabel(3, 'file')).toBe('3 files');
    expect(capitalize('hello')).toBe('Hello');
    expect(capitalize('')).toBe('');
  });
});

describe('installable', () => {
  it('allows only valid skills that do not collide', () => {
    expect(installable(makeSkill())).toBe(true);
    expect(installable(makeSkill({ valid: false }))).toBe(false);
    expect(installable(makeSkill({ collides: true }))).toBe(false);
    expect(installable(makeSkill({ valid: false, collides: true }))).toBe(false);
  });
});
