import { describe, expect, it } from 'vitest';
import type { Agent } from '@redcell/api-client';
import { agentSeconds, byLatestFinish, byStart } from './agents';

const agent = (id: string, extra: Partial<Agent> = {}): Agent => ({
  id, runId: 'r', name: id, role: 'executor', status: 'done', action: '', calls: 0, ...extra,
});

const at = (minute: number) => new Date(Date.UTC(2026, 0, 1, 12, minute)).toISOString();
const ids = (agents: Agent[]) => agents.map((a) => a.id);

describe('agentSeconds', () => {
  const now = Date.parse(at(1));

  it('is null without a valid start', () => {
    expect(agentSeconds(agent('a', { status: 'running' }), now)).toBeNull();
    expect(agentSeconds(agent('a', { status: 'running', startedAt: 'nope' }), now)).toBeNull();
  });

  it('counts a running agent until now', () => {
    expect(agentSeconds(agent('a', { status: 'running', startedAt: at(0) }), now)).toBe(60);
  });

  it('is null for a failed agent without an end', () => {
    expect(agentSeconds(agent('a', { status: 'failed', startedAt: at(0) }), now)).toBeNull();
  });

  it('is not negative when the end is before the start', () => {
    expect(agentSeconds(agent('a', { startedAt: at(5), finishedAt: at(0) }), now)).toBe(0);
  });
});

describe('sorting agents', () => {
  it('sorts by start, then by id, with a missing start first', () => {
    const agents = [agent('c', { startedAt: at(1) }), agent('b', { startedAt: at(1) }), agent('a', { startedAt: at(2) }), agent('d')];
    expect(ids(agents.sort(byStart))).toEqual(['d', 'b', 'c', 'a']);
  });

  it('sorts by the newest finish, with a missing finish last', () => {
    const agents = [agent('a'), agent('b', { finishedAt: at(1) }), agent('c', { finishedAt: at(2) })];
    expect(ids(agents.sort(byLatestFinish))).toEqual(['c', 'b', 'a']);
  });
});
