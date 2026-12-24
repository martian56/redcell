import { describe, expect, it } from 'vitest';
import type { Agent, Decision, EventMsg } from '@redcell/api-client';
import { fmtCost, fmtShort } from '@/lib/format';
import { compactCommand, compactionEventLine, parseMainCompaction } from '@/lib/compaction';
import { buildTimeline, stepTitle } from './agentTimeline';
import { contextShort, contextText, contextTone, nextCompaction, sortAgents, spendParts } from './usage';

const agent = (id: string, extra: Partial<Agent> = {}): Agent => ({
  id, runId: 'r', name: id, role: 'executor', status: 'done', action: '', calls: 0, ...extra,
});

describe('context use', () => {
  it('shows a percentage of a known size', () => {
    const a = agent('a', { contextTokens: 182_400, contextWindow: 262_144 });
    expect(contextShort(a)).toBe('70%');
    expect(contextText(a)).toBe('182K of 262K tokens');
  });

  it('shows only tokens when the size of the model is not known and says when it is an estimate', () => {
    const a = agent('a', { contextTokens: 48_200, contextWindow: null, contextEstimated: true });
    expect(contextShort(a)).toBe('48K');
    expect(contextText(a)).toBe('About 48K tokens');
    expect(contextTone(a)).toBe('normal');
  });

  it('changes colour only near the point where it compacts', () => {
    const at = (tokens: number) => contextTone(agent('a', { contextTokens: tokens, contextWindow: 200_000 }), 160_000);
    expect([at(120_000), at(143_000), at(144_000), at(191_000)]).toEqual(['normal', 'normal', 'near', 'full']);
  });

  it('says when the next compaction happens', () => {
    expect(nextCompaction({ autoCompact: true, compactAtTokens: 209_715 })).toBe('Compacts by itself at 210K');
    expect(nextCompaction({ autoCompact: false, compactAtTokens: null })).toBe('Automatic compaction is off');
    expect(nextCompaction({ autoCompact: true, compactAtTokens: null })).toBe('Compacts when the model says it is full');
  });

  it('formats tokens and cost', () => {
    expect([950, 24_400, 999_600, 1_240_000, 12_000_000].map(fmtShort)).toEqual(['950', '24K', '1.0M', '1.2M', '12M']);
    expect([0, 0.004, 1.337].map(fmtCost)).toEqual(['$0.00', 'under $0.01', '$1.34']);
  });
});

describe('who spent what', () => {
  const root = agent('orchestrator', { role: 'root', inputTokens: 1000, outputTokens: 500, costUsd: 1 });
  const subs = [agent('a', { inputTokens: 100, costUsd: 3 }), agent('b', { inputTokens: 5000, costUsd: 2 })];

  it('sorts by tokens and by cost', () => {
    expect(sortAgents(subs, 'tokens').map((a) => a.id)).toEqual(['b', 'a']);
    expect(sortAgents(subs, 'cost').map((a) => a.id)).toEqual(['a', 'b']);
  });

  it('puts what no agent spent under other calls', () => {
    const parts = spendParts(root, subs, { tokens: 10_000, costUsd: 6.5 });
    expect(parts.map((p) => [p.label, p.tokens, p.cost])).toEqual([
      ['Orchestrator', 1500, 1], ['Sub-agents', 5100, 5], ['Other calls', 3400, 0.5],
    ]);
    expect(spendParts(agent('orchestrator', { role: 'root' }), [], { tokens: 10, costUsd: 0 })).toEqual([]);
  });
});

describe('compactions', () => {
  const event = (extra: object, source = 'orchestrator'): EventMsg => ({
    id: 'e', ts: '2026-01-01T00:00:00Z', runId: 'r', source, type: 'compaction',
    text: JSON.stringify({ id: 'c1', agent: source, before: 182_000, after: 24_000, trigger: 'auto', method: 'summary', ...extra }),
  });

  it('reads the event into one plain line', () => {
    expect(compactionEventLine(event({}).text)).toBe('Context compacted: 182K to 24K tokens');
    expect(compactionEventLine(event({ method: 'clip' }).text)).toBe('Old tool output shortened: 182K to 24K tokens');
    expect(compactionEventLine('not json')).toBe('Context compacted');
  });

  it('keeps only the main agent for the chat', () => {
    expect(parseMainCompaction(event({}))?.before).toBe(182_000);
    expect(parseMainCompaction(event({}, 'recon'))).toBeNull();
    expect(parseMainCompaction(event({ method: 'clip' }))).toBeNull();
  });

  it('reads the command with and without text', () => {
    expect(compactCommand('/compact')).toEqual({ focus: '' });
    expect(compactCommand(' /compact keep the notes\nabout /admin ')).toEqual({ focus: 'keep the notes\nabout /admin' });
    expect(compactCommand('/compactor')).toBeNull();
    expect(compactCommand('please /compact')).toBeNull();
  });
});

describe('the timeline of one agent', () => {
  const recon = agent('recon', { startedAt: '2026-01-01T10:00:00Z', finishedAt: '2026-01-01T10:10:00Z' });
  const step = (id: string, ts: string, extra: Partial<Decision> = {}): Decision => ({
    id, runId: 'r', sessionId: 's', agent: 'recon', intent: '', tool: 'run_command', args: '{"command":"id"}',
    resultSummary: 'uid=0', outcome: 'ok', rationale: 'Checking  the user', tokens: 0, ts, ...extra,
  });
  const event = (id: string, type: EventMsg['type'], text: string, ts = '2026-01-01T10:01:00Z'): EventMsg => ({
    id, ts, runId: 'r', source: 'recon', type, text,
  });

  it('names a step by its command or by its arguments', () => {
    expect(stepTitle(step('1', ''))).toBe('$ id');
    expect(stepTitle({ tool: 'nmap_scan', args: '{"target":"a.test","rationale":"why","ports":80}' })).toBe('nmap_scan a.test 80');
    expect(stepTitle({ tool: 'x', args: 'broken {' })).toBe('x broken {');
  });

  it('orders steps and events and does not repeat what a step already shows', () => {
    const rows = buildTimeline(
      recon,
      [step('2', '2026-01-01T10:02:00Z'), step('1', '2026-01-01T10:01:00Z')],
      [
        event('t', 'tool', '$ id'), event('w', 'thought', 'Checking the user'), event('o', 'thought', 'Another idea', '2026-01-01T10:01:30Z'),
        event('s', 'steer', 'delegated: map it', '2026-01-01T10:00:00Z'),
      ],
    );
    expect(rows.map((r) => r.id)).toEqual(['s', '1', 'o', '2']);
  });

  it('leaves out an earlier agent with the same name', () => {
    const rows = buildTimeline(recon, [step('old', '2026-01-01T08:00:00Z'), step('1', '2026-01-01T10:01:00Z')], []);
    expect(rows.map((r) => r.id)).toEqual(['1']);
  });

  it('falls back to the event stream when no steps were recorded', () => {
    expect(buildTimeline(recon, [], [event('t', 'tool', '$ id')]).map((r) => r.id)).toEqual(['t']);
  });
});

describe('two agents with one name', () => {
  it('shows each its own steps', () => {
    const twin = agent('ag-2', { name: 'recon', startedAt: '2026-01-01T10:00:00Z' });
    const step = (id: string, agentId: string): Decision => ({
      id, agentId, runId: 'r', sessionId: 's', agent: 'recon', intent: '', tool: 'x', args: '{}', resultSummary: '',
      outcome: 'ok', rationale: '', tokens: 0, ts: '2026-01-01T10:01:00Z',
    });
    expect(buildTimeline(twin, [step('a', 'ag-1'), step('b', 'ag-2')], []).map((r) => r.id)).toEqual(['b']);
  });
});

describe('requests to compact', () => {
  const line = (text: object) => compactionEventLine(JSON.stringify(text));

  it('read as sentences in the activity feed', () => {
    expect(line({ state: 'requested', agent: 'orchestrator', focus: '' })).toBe('Asked to compact the context');
    expect(line({ state: 'requested', agent: 'orchestrator', focus: 'the notes' })).toBe('Asked to compact the context and keep: the notes');
    expect(line({ state: 'skipped', agent: 'orchestrator', text: 'nothing to do' })).toBe('Nothing to do');
  });

  it('are answered in the chat even when only old output was shortened', () => {
    const event: EventMsg = {
      id: 'e', ts: '2026-01-01T00:00:00Z', runId: 'r', source: 'orchestrator', type: 'compaction',
      text: JSON.stringify({ id: 'c', agent: 'orchestrator', before: 9000, after: 5000, trigger: 'manual', method: 'clip' }),
    };
    expect(parseMainCompaction(event)?.after).toBe(5000);
  });
});
