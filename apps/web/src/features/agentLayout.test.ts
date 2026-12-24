import { describe, expect, it } from 'vitest';
import type { Agent } from '@redcell/api-client';
import { fitView, holdInPlace, layoutAgents, revealBox, roundsOf, runningBox, zoomAt } from './agentLayout';

const T0 = Date.parse('2026-12-01T10:00:00Z');
const at = (sec: number) => new Date(T0 + sec * 1000).toISOString();

function agent(id: string, start: number | null, end: number | null, extra: Partial<Agent> = {}): Agent {
  return {
    id, runId: 'r', name: id, role: 'executor', status: end === null ? 'running' : 'done', parentId: 'root', action: '', calls: 0,
    startedAt: start === null ? null : at(start), finishedAt: end === null ? null : at(end), ...extra,
  };
}

const root = agent('root', 0, null, { role: 'root', parentId: undefined });
const ids = (rounds: Agent[][]) => rounds.map((r) => r.map((a) => a.id));
const none = new Set<number>();

function longRun(count: number): Agent[] {
  const out = [root];
  for (let i = 0; i < count; i += 1) {
    const round = Math.floor(i / 3);
    const start = round * 100 + (i % 3);
    out.push(agent(`a${String(i).padStart(2, '0')}`, start, i >= count - 3 ? null : start + 60));
  }
  return out;
}

describe('roundsOf', () => {
  it('puts agents that started together in one round and opens a new one after a finish', () => {
    const agents = [agent('d', 90, null), agent('b', 5, 120), agent('a', 0, 60), agent('c', 9, 200), agent('e', 130, null)];
    expect(ids(roundsOf(agents))).toEqual([['a', 'b', 'c'], ['d', 'e']]);
  });

  it('opens a new round after a long pause even when nothing finished', () => {
    expect(ids(roundsOf([agent('a', 0, null), agent('b', 600, null)]))).toEqual([['a'], ['b']]);
  });

  it('keeps earlier rounds the same when agents finish or join', () => {
    const before = [agent('a', 0, 60), agent('b', 5, null), agent('c', 90, null)];
    const after = [agent('a', 0, 60), agent('b', 5, 95), agent('c', 90, 150), agent('d', 160, null)];
    expect(ids(roundsOf(before))).toEqual([['a', 'b'], ['c']]);
    expect(ids(roundsOf(after))).toEqual([['a', 'b'], ['c'], ['d']]);
  });

  it('keeps old rows without times in one first round', () => {
    expect(ids(roundsOf([agent('x', 10, null), agent('old2', null, null), agent('old1', null, null)]))).toEqual([['old1', 'old2'], ['x']]);
  });

  it('places a child of an executor to the right of its parent', () => {
    expect(ids(roundsOf([agent('p', 0, null), agent('c', 2, null, { parentId: 'p' })]))).toEqual([['p'], ['c']]);
  });
});

describe('layoutAgents', () => {
  it('folds a crowded round into one stack and keeps failures visible', () => {
    const done = Array.from({ length: 5 }, (_, i) => agent(`d${i}`, i, 300 + i));
    const agents = [root, ...done, agent('bad', 6, 300, { status: 'failed' }), agent('live', 7, null)];
    const closed = layoutAgents(agents, none);
    expect(closed.nodes.map((n) => [n.kind, n.agents.length])).toEqual([['chip', 1], ['card', 1], ['stack', 5]]);
    const open = layoutAgents(agents, new Set([0]));
    expect(open.nodes.filter((n) => n.kind === 'chip')).toHaveLength(6);
  });

  it('does not fold a handful of finished agents', () => {
    const done = Array.from({ length: 4 }, (_, i) => agent(`d${i}`, i, 300));
    expect(layoutAgents([root, ...done], none).nodes.map((n) => n.kind)).toEqual(['chip', 'chip', 'chip', 'chip']);
  });

  it('stays compact and free of overlaps with 60 agents', () => {
    const l = layoutAgents(longRun(60), none);
    expect(l.columns).toHaveLength(20);
    expect(l.nodes.filter((n) => n.kind === 'stack')).toHaveLength(19);
    expect(l.height).toBeLessThan(400);
    l.nodes.forEach((a, i) =>
      l.nodes.slice(i + 1).forEach((b) => {
        const apart = a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y;
        expect(apart).toBe(true);
      }),
    );
  });

  it('does not move anything when a new agent starts a round', () => {
    const agents = longRun(12).map((a) => (a.role === 'root' ? a : { ...a, status: 'done' as const, finishedAt: a.finishedAt ?? at(400) }));
    const before = layoutAgents(agents, none);
    const after = layoutAgents([...agents, agent('new', 900, null)], none);
    before.boxes.forEach((b, id) => expect(after.boxes.get(id)).toMatchObject({ x: b.x, y: b.y }));
  });
});

describe('view', () => {
  const size = { w: 600, h: 400 };

  it('holds the anchor on screen when columns before it change width', () => {
    const agents = [root, ...Array.from({ length: 5 }, (_, i) => agent(`d${i}`, i, 60)), agent('live', 100, null)];
    const before = layoutAgents(agents, none);
    const after = layoutAgents(agents, new Set([0]));
    const view = { x: 10, y: 10, k: 0.5 };
    const next = holdInPlace(view, before, after, size, 'live');
    const x = (v: typeof view, l: typeof before) => v.x + l.boxes.get('live')!.x * v.k;
    expect(after.boxes.get('live')!.x).toBeGreaterThan(before.boxes.get('live')!.x);
    expect(x(next, after)).toBeCloseTo(x(view, before));
  });

  it('keeps a stack in place when it opens', () => {
    const agents = [root, ...Array.from({ length: 5 }, (_, i) => agent(`d${i}`, i, 60))];
    const view = { x: 10, y: 10, k: 1 };
    expect(holdInPlace(view, layoutAgents(agents, none), layoutAgents(agents, new Set([0])), size, 'stack-0')).toBe(view);
  });

  it('moves only as far as needed to reveal the running agents', () => {
    const l = layoutAgents(longRun(30), none);
    const target = runningBox(l, size)!;
    const view = revealBox({ x: 20, y: 20, k: 1 }, target, size);
    expect(view.x + target.x + target.w).toBeLessThanOrEqual(size.w);
    expect(revealBox(view, target, size)).toBe(view);
  });

  it('fits the whole graph and zooms around the pointer', () => {
    const l = layoutAgents(longRun(30), none);
    const fit = fitView(l, size);
    expect(l.width * fit.k).toBeLessThanOrEqual(size.w);
    const zoomed = zoomAt({ x: 0, y: 0, k: 1 }, 1.5, 100, 50);
    expect((100 - zoomed.x) / zoomed.k).toBeCloseTo(100);
    expect((50 - zoomed.y) / zoomed.k).toBeCloseTo(50);
  });
});
