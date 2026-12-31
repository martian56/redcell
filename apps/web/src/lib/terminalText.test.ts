import { Terminal } from '@xterm/xterm';
import { expect, it, vi } from 'vitest';

vi.mock('@/lib/api', () => ({ apiMode: 'http', apiClient: {} }));
vi.mock('@/lib/query', () => ({ queryClient: {} }));

import { bufferText } from './terminals';

async function shown(text: string): Promise<string> {
  const term = new Terminal({ cols: 5, rows: 4 });
  await new Promise<void>((resolve) => term.write(text, resolve));
  return bufferText(term);
}

it.each([
  ['a wide character that did not fit in the last column', 'abcd\u754cX'],
  ['a wide character that ends the row', 'abc\u754cX'],
  ['plain text', 'abcdefX'],
  ['a real space at the end of the row', 'abcd efg'],
  ['a real space before a wide character', 'abcd \u754cX'],
])('joins a wrapped line with %s', async (_what, text) => {
  expect(await shown(text)).toBe(text);
});
