import { describe, expect, it } from 'vitest';
import {
  frontmatterName,
  kindsLabel,
  playbookErrorMessage,
  removeAction,
  sourceLabel,
  starterPlaybook,
  stripFrontmatter,
  withFrontmatterName,
} from './playbooks';
import { KIND_OPTIONS } from './sessionKinds';

const doc = '---\nname: SQL injection testing\ndescription: Test inputs.\nkinds: [network]\n---\n\n## Steps\n\nProbe it.\n';

describe('playbook frontmatter', () => {
  it('strips the frontmatter block and leading blank lines', () => {
    expect(stripFrontmatter(doc)).toBe('## Steps\n\nProbe it.\n');
    expect(stripFrontmatter('No frontmatter here')).toBe('No frontmatter here');
  });

  it('reads and rewrites the name', () => {
    expect(frontmatterName(doc)).toBe('SQL injection testing');
    expect(frontmatterName('---\nname: "Quoted"\n---\nbody')).toBe('Quoted');
    expect(frontmatterName('body only')).toBeNull();
    const renamed = withFrontmatterName(doc, 'Blind SQLi');
    expect(frontmatterName(renamed)).toBe('Blind SQLi');
    expect(stripFrontmatter(renamed)).toBe(stripFrontmatter(doc));
    expect(frontmatterName(withFrontmatterName('---\ndescription: x\n---\nbody', 'Added'))).toBe('Added');
  });

  it('reads a file from Windows', () => {
    const text = '\uFEFF---\r\nname: A\r\n---\r\n\r\nbody';
    expect(frontmatterName(text)).toBe('A');
    expect(stripFrontmatter(text)).toBe('body');
  });

  it('reads a missing name and a name in single quotes', () => {
    expect(frontmatterName('---\ndescription: x\n---\nbody')).toBeNull();
    expect(frontmatterName("---\nname: 'Quoted'\n---\nbody")).toBe('Quoted');
  });

  it('writes the name as typed', () => {
    expect(frontmatterName(withFrontmatterName(doc, '$& $1'))).toBe('$& $1');
  });

  it('leaves text without frontmatter alone', () => {
    expect(withFrontmatterName('body only', 'A')).toBe('body only');
  });

  it('builds a starter that carries the name', () => {
    const text = starterPlaybook('Pivoting');
    expect(frontmatterName(text)).toBe('Pivoting');
    expect(text).toMatch(/^kinds: /m);
    expect(text).toMatch(/^keywords: /m);
    expect(stripFrontmatter(text)).toMatch(/^## /);
  });
});

describe('playbook labels', () => {
  it('says where a playbook comes from', () => {
    expect(sourceLabel({ source: 'builtin', overridesBuiltin: false })).toBe('Built in');
    expect(sourceLabel({ source: 'custom', overridesBuiltin: true })).toBe('Built in');
    expect(sourceLabel({ source: 'directory', overridesBuiltin: false })).toBe('From the skills folder');
    expect(sourceLabel({ source: 'custom', overridesBuiltin: false })).toBe('Custom');
  });

  it('names kinds and treats an empty list as all kinds', () => {
    expect(kindsLabel(['network', 'osint'])).toBe('Network, OSINT');
    expect(kindsLabel([])).toBe('All kinds');
    expect(kindsLabel(['code'])).toBe(KIND_OPTIONS.find((k) => k.value === 'code')?.label);
  });

  it('picks delete, reset or nothing', () => {
    expect(removeAction({ source: 'custom', overridesBuiltin: false, customized: true })).toBe('delete');
    expect(removeAction({ source: 'custom', overridesBuiltin: true, customized: true })).toBe('reset');
    expect(removeAction({ source: 'builtin', overridesBuiltin: false, customized: true })).toBe('reset');
    expect(removeAction({ source: 'builtin', overridesBuiltin: false, customized: false })).toBeNull();
    expect(removeAction({ source: 'directory', overridesBuiltin: false, customized: false })).toBeNull();
  });
});

describe('playbookErrorMessage', () => {
  it('prefers the server detail', () => {
    const err = Object.assign(new Error('422 Unprocessable Entity on /skills/x'), { status: 422, detail: 'body is empty' });
    expect(playbookErrorMessage(err, 'fallback')).toBe('Body is empty');
  });

  it('reads a bare 422 message and falls back otherwise', () => {
    expect(playbookErrorMessage(new Error('422 name in the frontmatter does not match'), 'fallback')).toBe(
      'Name in the frontmatter does not match',
    );
    expect(playbookErrorMessage(Object.assign(new Error('422 Unprocessable Entity on /skills/x'), { status: 422 }), 'fallback')).toBe(
      'fallback',
    );
    expect(playbookErrorMessage(new Error('500 boom'), 'fallback')).toBe('fallback');
  });
});
