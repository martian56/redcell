import { describe, expect, it } from 'vitest';
import type { EventMsg } from '@redcell/api-client';
import { isImageType, liveStatus } from './ChatPanel';

function ev(type: EventMsg['type'], text: string, ts: string): EventMsg {
  return { id: `e-${ts}`, ts, runId: 'run-1', source: 'orchestrator', type, text };
}

describe('liveStatus', () => {
  const since = Date.parse('2026-01-01T00:00:10Z');

  it('surfaces the most recent activity after the operator message', () => {
    const events = [
      ev('tool', 'nmap -sV 10.0.0.1', '2026-01-01T00:00:12Z'),
      ev('thought', 'the login form looks injectable', '2026-01-01T00:00:11Z'),
    ];
    expect(liveStatus(events, since)).toEqual({ label: 'Running', detail: 'nmap -sV 10.0.0.1' });
  });

  it('ignores events older than the operator message', () => {
    const events = [ev('tool', 'stale command', '2026-01-01T00:00:05Z')];
    expect(liveStatus(events, since)).toEqual({ label: 'Thinking' });
  });

  it('skips event types it does not surface and collapses whitespace', () => {
    const events = [
      ev('steer', 'operator steered', '2026-01-01T00:00:13Z'),
      ev('thought', 'first  I  will\nmap the host', '2026-01-01T00:00:12Z'),
    ];
    expect(liveStatus(events, since)).toEqual({ label: 'Thinking', detail: 'first I will map the host' });
  });

  it('falls back to a generic label when there is no fresh activity', () => {
    expect(liveStatus([], since)).toEqual({ label: 'Thinking' });
  });
});

describe('isImageType', () => {
  it('is true for image content types', () => {
    expect(isImageType('image/png')).toBe(true);
    expect(isImageType('image/jpeg')).toBe(true);
  });

  it('is false for non-image content types', () => {
    expect(isImageType('application/pdf')).toBe(false);
    expect(isImageType('text/plain')).toBe(false);
  });

  it('does not throw when the content type is missing (issue #320)', () => {
    expect(isImageType(undefined)).toBe(false);
    expect(isImageType('')).toBe(false);
  });
});
