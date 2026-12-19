import { describe, expect, it } from 'vitest';
import type { ShellStatus } from '@redcell/api-client';
import { defaultShell, isShellClosed, isShellUsable, orderShells } from './shells';

const shell = (id: string, status: ShellStatus) => ({ id, status });

describe('isShellUsable', () => {
  it('rejects a closed shell', () => {
    expect(isShellUsable({ status: 'closed' })).toBe(false);
    expect(isShellClosed({ status: 'closed' })).toBe(true);
  });

  it('accepts running and idle shells', () => {
    expect(isShellUsable({ status: 'running' })).toBe(true);
    expect(isShellUsable({ status: 'idle' })).toBe(true);
    expect(isShellClosed({ status: 'idle' })).toBe(false);
  });
});

describe('orderShells', () => {
  it('puts running shells first, then open ones, then closed ones', () => {
    const list = [
      shell('a', 'closed'),
      shell('b', 'running'),
      shell('c', 'idle'),
      shell('d', 'running'),
      shell('e', 'closed'),
    ];
    expect(orderShells(list).map((s) => s.id)).toEqual(['b', 'd', 'c', 'a', 'e']);
  });

  it('does not mutate its input', () => {
    const list = [shell('a', 'closed'), shell('b', 'running')];
    orderShells(list);
    expect(list.map((s) => s.id)).toEqual(['a', 'b']);
  });
});

describe('defaultShell', () => {
  it('prefers the first running shell', () => {
    expect(defaultShell([shell('a', 'closed'), shell('b', 'idle'), shell('c', 'running')])?.id).toBe('c');
  });

  it('falls back to the first open shell when none is running', () => {
    expect(defaultShell([shell('a', 'closed'), shell('b', 'idle')])?.id).toBe('b');
  });

  it('falls back to the first shell when every shell is closed', () => {
    expect(defaultShell([shell('a', 'closed'), shell('b', 'closed')])?.id).toBe('a');
  });

  it('returns undefined for an empty list', () => {
    expect(defaultShell([])).toBeUndefined();
  });
});
