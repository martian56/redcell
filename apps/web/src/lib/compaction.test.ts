import { describe, expect, it } from 'vitest';
import type { EventMsg } from '@redcell/api-client';
import { parseChatCompaction, parseCompaction } from './compaction';

const event = (body: unknown, extra: Partial<EventMsg> = {}): EventMsg => ({
  id: 'e',
  ts: '2026-01-01T00:00:00Z',
  runId: 'r',
  source: 'orchestrator',
  type: 'compaction',
  text: JSON.stringify(body),
  ...extra,
});

const sizes = { id: 'c1', before: 182_000, after: 24_000 };

describe('parseCompaction', () => {
  it('fills in what the event leaves out', () => {
    expect(parseCompaction(event(sizes))).toMatchObject({
      ...sizes,
      trigger: 'auto',
      method: 'summary',
      agent: 'orchestrator',
    });
  });

  it('uses the defaults for an unknown trigger and method', () => {
    expect(parseCompaction(event({ ...sizes, trigger: 'x', method: 'y' }))).toMatchObject({
      trigger: 'auto',
      method: 'summary',
    });
  });

  it('ignores an event that it cannot read', () => {
    expect(parseCompaction(event({ ...sizes, before: '182000' }))).toBeNull();
    expect(parseCompaction(event(null))).toBeNull();
    expect(parseCompaction(event(sizes, { type: 'plan' }))).toBeNull();
  });
});

describe('parseChatCompaction', () => {
  it('has a text for a skipped compaction without a reason', () => {
    expect(parseChatCompaction(event({ state: 'skipped', agent: 'planner' }))).toMatchObject({
      skipped: 'Nothing was compacted',
    });
  });

  it('shows only the main agents', () => {
    expect(parseChatCompaction(event({ state: 'requested', agent: 'recon' }))).toBeNull();
  });
});
