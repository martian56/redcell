import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { expect, it } from 'vitest';

const read = (file: string) => readFileSync(resolve(import.meta.dirname, file), 'utf8');

it('design.css only uses background tokens that exist', () => {
  const used = new Set([...read('design.css').matchAll(/var\((--bg[\w-]*)\)/g)].map((m) => m[1]!));
  const tokens = read('tokens.css');
  expect(used).toContain('--bg-sub');
  expect([...used].filter((name) => !tokens.includes(`${name}:`))).toEqual([]);
});
