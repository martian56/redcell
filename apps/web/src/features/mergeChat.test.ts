import { describe, expect, it } from 'vitest';
import type { ChatMessage } from '@redcell/api-client';
import { mergeChat } from './hooks';

const msg = (id: string, runId: string, ts: string): ChatMessage => ({ id, runId, role: 'operator', text: id, ts });

describe('mergeChat', () => {
  it('dedupes by id and keeps the thread in time order across runs', () => {
    const history = [msg('a', 'run-1', '2026-12-01T09:00:00Z'), msg('c', 'run-2', '2026-12-02T09:00:00Z')];
    const live = [msg('c', 'run-2', '2026-12-02T09:00:00Z'), msg('b', 'run-1', '2026-12-01T10:00:00Z')];
    expect(mergeChat(history, live).map((m) => m.id)).toEqual(['a', 'b', 'c']);
  });

  it('returns the same array when nothing is new', () => {
    const history = [msg('a', 'run-1', '2026-12-01T09:00:00Z')];
    expect(mergeChat(history, [history[0]!])).toBe(history);
  });
});
