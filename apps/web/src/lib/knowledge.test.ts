import { describe, expect, it } from 'vitest';
import type { EventMsg } from '@redcell/api-client';
import { eventText } from './plan';
import { knowledgeEntryPath, knowledgeOrigin, originLabel, parseKnowledgeUse, uniqueEntries } from './knowledge';

const event = (text: string, type: EventMsg['type'] = 'knowledge'): EventMsg => ({
  id: 'e1', ts: '2026-12-01T09:00:00Z', runId: 'run-1', source: 'web', type, text,
});
const entry = (id: string) => ({ id, text: `text ${id}`, category: 'technique', source: 'run' });

describe('knowledge events', () => {
  it('reads the entries and skips broken ones', () => {
    const use = parseKnowledgeUse(event(JSON.stringify({ objective: 'Test the login', entries: [entry('k1'), { id: 5 }, null] })));
    expect(use?.entries).toEqual([entry('k1')]);
    expect(use?.runId).toBe('run-1');
  });

  it('ignores other events and unreadable text', () => {
    expect(parseKnowledgeUse(event('{}', 'plan'))).toBeNull();
    expect(parseKnowledgeUse(event('not json'))).toBeNull();
    expect(parseKnowledgeUse(event('{"entries": []}'))).toBeNull();
  });

  it('gives the activity feed a plain line', () => {
    expect(eventText(event(JSON.stringify({ objective: 'Test the login', entries: [entry('k1')] })))).toBe(
      'Used 1 knowledge entry for: Test the login',
    );
    expect(eventText(event('broken'))).toBe('Used the knowledge base');
  });

  it('lists an entry once when several agents used it', () => {
    const use = (id: string, ...entries: string[]) => ({
      id, runId: 'run-1', ts: '', objective: '', entries: entries.map(entry),
    });
    expect(uniqueEntries([use('a', 'k1', 'k2'), use('b', 'k2', 'k3')]).map((e) => e.id)).toEqual(['k1', 'k2', 'k3']);
  });
});

describe('knowledge origin', () => {
  it('tells learned, imported and written entries apart', () => {
    expect([null, 'run', 'mitre-attack'].map(knowledgeOrigin)).toEqual(['operator', 'learned', 'imported']);
    expect(originLabel('mitre-attack')).toBe('Imported from mitre-attack');
    expect(knowledgeEntryPath('ke/1')).toBe('/knowledge?tab=knowledge&entry=ke%2F1');
  });
});
