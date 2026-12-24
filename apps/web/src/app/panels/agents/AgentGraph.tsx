import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type FocusEvent, type PointerEvent } from 'react';
import type { Agent } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { fmtDuration, hhmmss } from '@/lib/format';
import { GROUP_LABEL, GROUP_TONE, agentSeconds, callsText, groupOf, type AgentGroup } from '@/features/agents';
import {
  RAIL_Y,
  ROOT_W,
  fitView,
  holdInPlace,
  layoutAgents,
  revealBox,
  runningBox,
  zoomAt,
  type Box,
  type GraphLayout,
  type GraphNode,
  type Size,
  type View,
} from '@/features/agentLayout';
import { StatusDot } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';
import { ContextUse } from './ContextUse';

const PAINT_ORDER: AgentGroup[] = ['done', 'stopped', 'failed', 'waiting', 'running'];
const RADIUS = 6;
const ZOOM_STEP = 1.25;
const CONTROLS_H = 32;
const HOME: View = { x: 20, y: 20, k: 1 };

const controlClass =
  'inline-flex h-7 items-center justify-center rounded-[5px] px-2 text-[11px] font-medium text-muted transition-colors hover:bg-elev hover:text-text';

function branch(dropX: number, node: Box, fromRoot: boolean): string {
  const y = node.y + node.h / 2;
  const down = `V${y - RADIUS} Q${dropX} ${y} ${dropX + RADIUS} ${y} H${node.x}`;
  return fromRoot
    ? `M${ROOT_W} ${RAIL_Y} H${dropX - RADIUS} Q${dropX} ${RAIL_Y} ${dropX} ${RAIL_Y + RADIUS} ${down}`
    : `M${dropX} ${RAIL_Y} ${down}`;
}

function direct(parent: Box, node: Box): string {
  const x1 = parent.x + parent.w;
  const y1 = parent.y + parent.h / 2;
  const y2 = node.y + node.h / 2;
  const mid = (x1 + node.x) / 2;
  return `M${x1} ${y1} C${mid} ${y1} ${mid} ${y2} ${node.x} ${y2}`;
}

function Edges({ layout, matches }: { layout: GraphLayout; matches: ReadonlySet<string> | null }) {
  const rootId = layout.root?.agent.id;
  const last = layout.columns[layout.columns.length - 1];
  const edges = layout.nodes
    .filter((n) => n.agents.length)
    .map((n) => ({ node: n, group: groupOf(n.agents[0]!.status) }))
    .sort((a, b) => PAINT_ORDER.indexOf(a.group) - PAINT_ORDER.indexOf(b.group));
  return (
    <svg className="pointer-events-none absolute left-0 top-0" width={layout.width} height={layout.height} style={{ overflow: 'visible' }} aria-hidden="true">
      {layout.root && last ? (
        <path d={`M${ROOT_W} ${RAIL_Y} H${last.dropX}`} stroke="var(--color-faint2)" strokeWidth={1.5} fill="none" />
      ) : null}
      {edges.map(({ node, group }) => {
        const parentId = node.agents[0]!.parentId;
        const parent = parentId && parentId !== rootId ? layout.boxes.get(parentId) : undefined;
        const nested = parent && parent.x < node.x;
        if (!nested && !layout.root) return null;
        const running = group === 'running';
        const dropX = layout.columns[node.column]!.dropX;
        const faded = matches && !node.agents.some((a) => matches.has(a.id));
        return (
          <path
            key={node.key}
            data-status={group}
            d={nested ? direct(parent, node) : branch(dropX, node, running)}
            stroke={running ? GROUP_TONE.running : `color-mix(in srgb, ${GROUP_TONE[group]} 55%, var(--color-bg2))`}
            strokeWidth={running ? 2 : 1.5}
            fill="none"
            opacity={faded ? 0.25 : 1}
          />
        );
      })}
    </svg>
  );
}

interface NodeProps {
  node: GraphNode;
  now: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

function Card({ node, now, selectedId, onSelect }: NodeProps) {
  const agent = node.agents[0]!;
  const group = groupOf(agent.status);
  const seconds = agentSeconds(agent, now);
  return (
    <button
      type="button"
      onClick={() => onSelect(agent.id)}
      aria-current={selectedId === agent.id ? 'true' : undefined}
      data-tip={agent.objective || undefined}
      className={cn(
        'flex h-full w-full select-none flex-col justify-between rounded-[var(--radius)] border bg-panel2 px-2.5 py-2 text-left hover:border-faint2',
        selectedId === agent.id ? 'border-accent shadow-[0_0_0_1px_var(--color-accent)]' : 'border-border2',
      )}
    >
      <span className="flex w-full items-center gap-2">
        <StatusDot color={GROUP_TONE[group]} glow={group === 'running'} className="flex-none" />
        <span className="min-w-0 flex-1 truncate font-mono text-xs font-semibold">{agent.name}</span>
        <span className="flex-none font-mono text-[10px] tabular-nums text-faint">{seconds === null ? '' : fmtDuration(seconds)}</span>
      </span>
      <span className="block w-full truncate text-[11px] text-text">{agent.objective}</span>
      <span className="block w-full truncate font-mono text-[10.5px] text-muted">{agent.action}</span>
      <span className="flex w-full items-center gap-3 font-mono text-[10px] tabular-nums text-faint">
        <span style={{ color: GROUP_TONE[group] }}>{GROUP_LABEL[group]}</span>
        <span>{callsText(agent)}</span>
        <ContextUse agent={agent} className="ml-auto" />
      </span>
    </button>
  );
}

function Chip({ node, selectedId, onSelect }: NodeProps) {
  const agent = node.agents[0]!;
  const group = groupOf(agent.status);
  const tip = [agent.objective, agent.outcome].filter(Boolean).join('\n');
  return (
    <button
      type="button"
      onClick={() => onSelect(agent.id)}
      aria-label={`${agent.name}, ${GROUP_LABEL[group].toLowerCase()}`}
      aria-current={selectedId === agent.id ? 'true' : undefined}
      data-tip={tip || undefined}
      className={cn(
        'flex h-full w-full select-none items-center gap-2 rounded-[6px] border bg-bg2 px-2 text-left text-muted hover:border-faint2 hover:text-text',
        selectedId === agent.id ? 'border-accent shadow-[0_0_0_1px_var(--color-accent)]' : 'border-border2',
      )}
    >
      <StatusDot color={GROUP_TONE[group]} className="h-1.5 w-1.5 flex-none" />
      <span className="min-w-0 truncate font-mono text-[10.5px]">{agent.name}</span>
    </button>
  );
}

function Stack({
  node,
  open,
  selectedId,
  matches,
  onToggle,
}: {
  node: GraphNode;
  open: boolean;
  selectedId: string | null;
  matches: ReadonlySet<string> | null;
  onToggle: () => void;
}) {
  const total = node.agents.length;
  const hits = matches ? node.agents.filter((a) => matches.has(a.id)).length : total;
  const holdsSelected = !open && node.agents.some((a) => a.id === selectedId);
  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={onToggle}
      className={cn(
        'flex h-full w-full select-none items-center gap-1.5 whitespace-nowrap rounded-[6px] border bg-elev px-2 text-[10.5px] tabular-nums text-text hover:border-faint2',
        holdsSelected ? 'border-accent' : 'border-border2',
      )}
    >
      <StatusDot color={GROUP_TONE.done} className="h-1.5 w-1.5 flex-none" />
      {hits === total ? `${total} done` : `${hits} of ${total}`}
      <Icon name={open ? 'chevronUp' : 'chevronDown'} size={11} className="ml-auto text-faint" />
    </button>
  );
}

function useSize(ref: React.RefObject<HTMLDivElement | null>): Size {
  const [size, setSize] = useState<Size>({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const read = () => setSize((s) => (s.w === el.clientWidth && s.h === el.clientHeight ? s : { w: el.clientWidth, h: el.clientHeight }));
    read();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(read);
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}

export function AgentGraph({
  agents,
  matches,
  now,
  selectedId,
  onSelect,
}: {
  agents: Agent[];
  matches: ReadonlySet<string> | null;
  now: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set());
  const layout = useMemo(() => layoutAgents(agents, expanded), [agents, expanded]);
  const viewport = useRef<HTMLDivElement>(null);
  const size = useSize(viewport);
  const [view, setView] = useState<View>(HOME);
  const [follow, setFollow] = useState(true);
  const [panning, setPanning] = useState(false);
  const drag = useRef<{ x: number; y: number; from: View } | null>(null);
  const shown = useRef<{ layout: GraphLayout; size: Size } | null>(null);
  const anchor = useRef<string | null>(null);

  useLayoutEffect(() => {
    if (!size.w || !size.h) return;
    const before = shown.current;
    shown.current = { layout, size };
    const room = { w: size.w, h: size.h - CONTROLS_H };
    const held = anchor.current;
    anchor.current = null;
    setView((v) => {
      const target = runningBox(layout, { w: (room.w - 40) / v.k, h: (room.h - 40) / v.k });
      if (!before) return target ? revealBox(v, target, room) : fitView(layout, size);
      if (follow && target && before.size !== size) return revealBox({ ...HOME, k: v.k }, target, room);
      const next = before.layout === layout ? v : holdInPlace(v, before.layout, layout, size, held);
      return follow && target ? revealBox(next, target, room) : next;
    });
  }, [layout, size, follow]);

  const zoomBy = useCallback((factor: number, px: number, py: number) => setView((v) => zoomAt(v, factor, px, py)), []);

  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const delta = Math.max(-120, Math.min(120, e.deltaMode === 1 ? e.deltaY * 30 : e.deltaY));
      zoomBy(Math.exp(-delta * 0.0018), e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [zoomBy]);

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as Element).closest('button')) return;
    drag.current = { x: e.clientX, y: e.clientY, from: view };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!panning && Math.hypot(dx, dy) < 3) return;
    setPanning(true);
    setFollow(false);
    setView({ ...d.from, x: d.from.x + dx, y: d.from.y + dy });
  };
  const endPan = () => {
    drag.current = null;
    setPanning(false);
  };

  const onNodeFocus = (e: FocusEvent, box: Box) => {
    if (e.target.matches(':focus-visible')) setView((v) => revealBox(v, box, size));
  };

  const toggleStack = (node: GraphNode) => {
    anchor.current = node.key;
    setExpanded((open) => {
      const next = new Set(open);
      if (!next.delete(node.column)) next.add(node.column);
      return next;
    });
  };

  const faded = (node: GraphNode) => !!matches && !node.agents.some((a) => matches.has(a.id));
  const root = layout.root;

  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={viewport}
        role="group"
        aria-label="Agent graph"
        className={cn('absolute inset-0 touch-none overflow-hidden', panning ? 'cursor-grabbing' : 'cursor-grab')}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endPan}
        onPointerCancel={endPan}
        onScroll={(e) => {
          e.currentTarget.scrollLeft = 0;
          e.currentTarget.scrollTop = 0;
        }}
      >
        <div
          data-testid="agent-graph-canvas"
          className="absolute left-0 top-0 origin-top-left"
          style={{ width: layout.width, height: layout.height, transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}
        >
          <Edges layout={layout} matches={matches} />
          {layout.columns.map((c) =>
            c.startedAt === null ? null : (
              <span
                key={c.index}
                className="pointer-events-none absolute font-mono text-[10px] tabular-nums text-faint"
                style={{ left: c.x, top: RAIL_Y - 18 }}
              >
                {hhmmss(new Date(c.startedAt).toISOString()).slice(0, 5)}
              </span>
            ),
          )}
          {root ? (
            <div className="absolute" style={{ left: root.x, top: root.y, width: root.w, height: root.h }} onFocus={(e) => onNodeFocus(e, root)}>
              <button
                type="button"
                onClick={() => onSelect(root.agent.id)}
                aria-current={selectedId === root.agent.id ? 'true' : undefined}
                className={cn(
                  'flex h-full w-full select-none flex-col justify-center gap-1 rounded-[var(--radius)] border bg-panel2 px-2.5 text-left hover:border-faint2',
                  selectedId === root.agent.id ? 'border-accent shadow-[0_0_0_1px_var(--color-accent)]' : 'border-border2',
                )}
              >
                <span className="flex w-full items-center gap-2">
                  <StatusDot color={GROUP_TONE[groupOf(root.agent.status)]} className="flex-none" />
                  <span className="min-w-0 truncate font-mono text-xs font-semibold">{root.agent.name}</span>
                  <ContextUse agent={root.agent} className="ml-auto flex-none font-mono text-[10px] tabular-nums text-faint" />
                </span>
                <span className="block w-full truncate text-[11px] text-muted">{root.agent.action}</span>
              </button>
            </div>
          ) : null}
          {layout.nodes.map((node) => {
            const props = { node, now, selectedId, onSelect };
            return (
              <div
                key={node.key}
                data-kind={node.kind}
                className="absolute"
                style={{ left: node.x, top: node.y, width: node.w, height: node.h, opacity: faded(node) ? 0.25 : undefined }}
                onFocus={(e) => onNodeFocus(e, node)}
              >
                {node.kind === 'card' ? <Card {...props} /> : null}
                {node.kind === 'chip' ? <Chip {...props} /> : null}
                {node.kind === 'stack' ? (
                  <Stack
                    node={node}
                    open={expanded.has(node.column)}
                    selectedId={selectedId}
                    matches={matches}
                    onToggle={() => toggleStack(node)}
                  />
                ) : null}
              </div>
            );
          })}
        </div>
      </div>
      <div className="absolute bottom-2 right-2 flex items-center gap-0.5 rounded-[var(--radius)] border border-border bg-bg2 p-0.5">
        <button type="button" className={controlClass} aria-label="Zoom out" onClick={() => zoomBy(1 / ZOOM_STEP, size.w / 2, size.h / 2)}>
          <Icon name="minus" size={13} />
        </button>
        <span className="w-9 text-center font-mono text-[10px] tabular-nums text-faint">{Math.round(view.k * 100)}%</span>
        <button type="button" className={controlClass} aria-label="Zoom in" onClick={() => zoomBy(ZOOM_STEP, size.w / 2, size.h / 2)}>
          <Icon name="plus" size={13} />
        </button>
        <button type="button" className={controlClass} onClick={() => setView(fitView(layout, size))}>
          Fit
        </button>
        <button
          type="button"
          aria-pressed={follow}
          data-tip="Keep the newest running agents in view"
          className={cn(controlClass, follow && 'bg-elev text-text')}
          onClick={() => setFollow((f) => !f)}
        >
          Follow
        </button>
      </div>
    </div>
  );
}
