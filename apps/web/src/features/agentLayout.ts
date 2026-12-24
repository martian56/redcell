import type { Agent } from '@redcell/api-client';
import { byStart, groupOf, isActive, splitAgents, timeOf } from './agents';

export const ROUND_GAP_MS = 180_000;
export const FOLD_ABOVE = 4;
export const CROWDED_ABOVE = 40;
export const CROWDED_FOLD_ABOVE = 2;

export const ROOT_W = 232;
export const ROOT_H = 64;
export const RAIL_Y = ROOT_H / 2;
const CARD_W = 216;
const CARD_H = 88;
const CHIP_W = 148;
const CHIP_H = 26;
const STACK_W = 92;
const TOP_Y = RAIL_Y + 26;
const GAP_X = 48;
const GAP_Y = 8;
const DROP = 24;

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface GraphNode extends Box {
  key: string;
  kind: 'card' | 'chip' | 'stack';
  column: number;
  agents: Agent[];
}

export interface GraphColumn {
  index: number;
  x: number;
  dropX: number;
  startedAt: number | null;
}

export interface GraphLayout {
  root: (Box & { agent: Agent }) | null;
  nodes: GraphNode[];
  columns: GraphColumn[];
  boxes: Map<string, Box>;
  width: number;
  height: number;
}

export function roundsOf(executors: Agent[]): Agent[][] {
  const sorted = [...executors].sort(byStart);
  const round = new Map<string, number>();
  let current = -1;
  let firstFinish = Infinity;
  let previous: number | null = null;
  sorted.forEach((agent, i) => {
    const start = timeOf(agent.startedAt);
    const opens =
      i === 0 ||
      (start !== null && (previous === null || start >= firstFinish || start - previous > ROUND_GAP_MS));
    if (opens) {
      current += 1;
      firstFinish = Infinity;
    }
    round.set(agent.id, current);
    previous = start;
    firstFinish = Math.min(firstFinish, timeOf(agent.finishedAt) ?? Infinity);
  });

  const byId = new Map(sorted.map((a) => [a.id, a]));
  const columnOf = (agent: Agent, seen: Set<string>): number => {
    const own = round.get(agent.id) ?? 0;
    const parent = agent.parentId ? byId.get(agent.parentId) : undefined;
    if (!parent || seen.has(parent.id)) return own;
    return Math.max(own, columnOf(parent, new Set(seen).add(parent.id)) + 1);
  };
  const columns = new Map<number, Agent[]>();
  sorted.forEach((agent) => {
    const c = columnOf(agent, new Set([agent.id]));
    columns.set(c, [...(columns.get(c) ?? []), agent]);
  });
  return [...columns.entries()].sort((a, b) => a[0] - b[0]).map(([, agents]) => agents);
}

export function layoutAgents(agents: Agent[], expanded: ReadonlySet<number>): GraphLayout {
  const { root, executors } = splitAgents(agents);
  const foldAbove = executors.length > CROWDED_ABOVE ? CROWDED_FOLD_ABOVE : FOLD_ABOVE;
  const nodes: GraphNode[] = [];
  const columns: GraphColumn[] = [];
  const boxes = new Map<string, Box>();
  let x = root ? ROOT_W + GAP_X : DROP;
  let height = ROOT_H;

  roundsOf(executors).forEach((members, index) => {
    const done = members.filter((a) => groupOf(a.status) === 'done');
    const folds = done.length > foldAbove;
    const open = folds && expanded.has(index);
    let y = TOP_Y;
    let width = 0;
    const place = (kind: GraphNode['kind'], key: string, of: Agent[]) => {
      const w = kind === 'card' ? CARD_W : kind === 'chip' ? CHIP_W : STACK_W;
      const h = kind === 'card' ? CARD_H : CHIP_H;
      const node: GraphNode = { key, kind, column: index, agents: of, x, y, w, h };
      nodes.push(node);
      boxes.set(key, node);
      of.forEach((a) => boxes.set(a.id, node));
      width = Math.max(width, w);
      y += h + GAP_Y;
    };
    const single = (a: Agent) => place(isActive(a) ? 'card' : 'chip', a.id, [a]);

    members.filter((a) => !folds || groupOf(a.status) !== 'done').forEach(single);
    if (folds) place('stack', `stack-${index}`, done);
    if (open) done.forEach(single);

    columns.push({ index, x, dropX: x - DROP, startedAt: timeOf(members[0]?.startedAt) });
    height = Math.max(height, y - GAP_Y);
    x += width + GAP_X;
  });

  const rootBox = root ? { agent: root, x: 0, y: 0, w: ROOT_W, h: ROOT_H } : null;
  if (rootBox) boxes.set(rootBox.agent.id, rootBox);
  return { root: rootBox, nodes, columns, boxes, width: Math.max(ROOT_W, x - GAP_X), height };
}

export interface View {
  x: number;
  y: number;
  k: number;
}

export interface Size {
  w: number;
  h: number;
}

export const MIN_ZOOM = 0.2;
export const MAX_ZOOM = 1.6;
const PAD = 20;

const clampZoom = (k: number) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, k));

export function zoomAt(view: View, factor: number, px: number, py: number): View {
  const k = clampZoom(view.k * factor);
  const ratio = k / view.k;
  return { k, x: px - (px - view.x) * ratio, y: py - (py - view.y) * ratio };
}

export function fitView(layout: GraphLayout, size: Size): View {
  const k = Math.min((size.w - PAD * 2) / layout.width, (size.h - PAD * 2) / layout.height, 1);
  return { k: clampZoom(k), x: PAD, y: PAD };
}

function nudge(from: number, to: number, room: number): number {
  if (from < PAD || to - from > room - PAD * 2) return PAD - from;
  return to > room - PAD ? room - PAD - to : 0;
}

export function revealBox(view: View, box: Box, size: Size): View {
  const left = view.x + box.x * view.k;
  const top = view.y + box.y * view.k;
  const dx = nudge(left, left + box.w * view.k, size.w);
  const dy = nudge(top, top + box.h * view.k, size.h);
  return dx || dy ? { ...view, x: view.x + dx, y: view.y + dy } : view;
}

export function runningBox(layout: GraphLayout, room: Size): Box | null {
  let box: Box | null = null;
  const newestFirst = layout.nodes.filter((n) => n.agents[0]?.status === 'running' && n.kind === 'card').reverse();
  for (const n of newestFirst) {
    if (!box) {
      box = { x: n.x, y: n.y, w: n.w, h: n.h };
      continue;
    }
    const x = Math.min(box.x, n.x);
    const y = Math.min(box.y, n.y);
    const next: Box = { x, y, w: Math.max(box.x + box.w, n.x + n.w) - x, h: Math.max(box.y + box.h, n.y + n.h) - y };
    if (next.w > room.w || next.h > room.h) break;
    box = next;
  }
  return box;
}

export function holdInPlace(view: View, before: GraphLayout, after: GraphLayout, size: Size, anchorId: string | null): View {
  let anchor = anchorId && before.boxes.has(anchorId) && after.boxes.has(anchorId) ? anchorId : null;
  if (!anchor) {
    const cx = (size.w / 2 - view.x) / view.k;
    const cy = (size.h / 2 - view.y) / view.k;
    let best = Infinity;
    before.boxes.forEach((b, id) => {
      if (!after.boxes.has(id)) return;
      const d = Math.hypot(b.x + b.w / 2 - cx, b.y + b.h / 2 - cy);
      if (d < best) {
        best = d;
        anchor = id;
      }
    });
  }
  const from = anchor ? before.boxes.get(anchor) : undefined;
  const to = anchor ? after.boxes.get(anchor) : undefined;
  if (!from || !to || (from.x === to.x && from.y === to.y)) return view;
  return { ...view, x: view.x + (from.x - to.x) * view.k, y: view.y + (from.y - to.y) * view.k };
}
