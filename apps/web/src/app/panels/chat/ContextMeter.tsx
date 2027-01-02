import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent } from 'react';
import { createPortal } from 'react-dom';
import type { Agent, RunContext } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { fmtCost, fmtShort } from '@/lib/format';
import { byStart, isActive, splitAgents } from '@/features/agents';
import { useAgentGraph, useModelFacts, useRun } from '@/features/hooks';
import { costUnknown } from '@/lib/modelMeta';
import {
  TONE_COLOR,
  contextShare,
  contextShort,
  contextText,
  contextTone,
  hasContext,
  nextCompaction,
  sharePercent,
  timesCompacted,
} from '@/features/usage';
import { ContextBar } from '../agents/ContextUse';
import { useSelectAgent } from '../agents/useSelectAgent';

const OPEN_DELAY = 180;
const CLOSE_DELAY = 320;
const R = 6.5;
const WIDTH = 300;
const EDGE = 8;

function placeAbove(anchor: HTMLElement): CSSProperties {
  const box = (anchor.closest('[data-composer]') ?? anchor).getBoundingClientRect();
  const width = Math.min(WIDTH, window.innerWidth - EDGE * 2);
  const left = Math.min(Math.max(EDGE, box.right - width), window.innerWidth - width - EDGE);
  return { left, width, bottom: window.innerHeight - box.top + EDGE, maxHeight: Math.max(160, box.top - EDGE * 2) };
}
const AROUND = 2 * Math.PI * R;

function Ring({ share, color }: { share: number | null; color: string }) {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" className="flex-none -rotate-90">
      <circle cx="9" cy="9" r={R} fill="none" stroke="color-mix(in srgb, var(--color-faint) 40%, transparent)" strokeWidth="2.5" />
      {share !== null ? (
        <circle
          cx="9"
          cy="9"
          r={R}
          fill="none"
          stroke={color}
          strokeWidth="2.5"
          strokeDasharray={`${Math.max(0.03, share) * AROUND} ${AROUND}`}
        />
      ) : null}
    </svg>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-muted">{label}</dt>
      <dd className="font-mono text-[11.5px] tabular-nums text-text">{value}</dd>
    </div>
  );
}

function SubAgents({ agents, onWatch }: { agents: Agent[]; onWatch: (id: string) => void }) {
  if (!agents.length) return null;
  return (
    <div className="mt-3 border-t border-border pt-2">
      <div className="mb-1 text-[11.5px] text-faint">Working now</div>
      <ul className="-mx-1.5 max-h-40 overflow-auto">
        {agents.map((a) => (
          <li key={a.id}>
            <button
              type="button"
              onClick={() => onWatch(a.id)}
              data-tip={hasContext(a) ? contextText(a) : undefined}
              className="flex w-full items-center gap-2.5 rounded-md px-1.5 py-1 text-left hover:bg-elev"
            >
              <span className="min-w-0 flex-1 truncate text-[12px] text-text">{a.name}</span>
              {a.contextWindow ? <ContextBar agent={a} className="w-14" /> : null}
              <span className="w-9 flex-none text-right font-mono text-[11px] tabular-nums text-muted">{contextShort(a)}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function MeterPopover({
  runId,
  context,
  agent,
  busy,
  onCompact,
  onClose,
}: {
  runId: string;
  context: RunContext;
  agent: Agent;
  busy: boolean;
  onCompact: () => void;
  onClose: () => void;
}) {
  const { data: graph } = useAgentGraph(runId);
  const { data: run } = useRun(runId);
  const provider = run?.model === agent.model ? run?.provider : null;
  const facts = useModelFacts(provider, agent.model);
  const cost = agent.costUsd ?? 0;
  const noCost = costUnknown(cost, (agent.inputTokens ?? 0) + (agent.outputTokens ?? 0), facts, provider);
  const { selectAgent } = useSelectAgent();
  const working = splitAgents(graph?.nodes ?? []).executors.filter(isActive).sort(byStart);
  const percent = sharePercent(agent);
  const waiting = busy || context.pending;
  return (
    <>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[13px] font-medium text-text">Context</span>
        <span className="font-mono text-[11.5px] tabular-nums text-muted">{percent === null ? '' : `${percent}%`}</span>
      </div>
      <div className="mt-0.5 text-[12px] text-muted">{contextText(agent)}</div>
      {agent.contextWindow ? <ContextBar agent={agent} compactAt={context.compactAtTokens} className="mt-2 h-1" /> : null}
      <p className="mt-2 text-[12px] text-faint">
        {nextCompaction(context)}. {timesCompacted(agent.compactions ?? 0)}.
      </p>
      <dl className="mt-3 flex flex-col gap-1 border-t border-border pt-2.5 text-[12px]">
        <Fact label="Input tokens" value={fmtShort(agent.inputTokens ?? 0)} />
        <Fact label="Output tokens" value={fmtShort(agent.outputTokens ?? 0)} />
        <Fact label="Cost" value={noCost ? 'Unknown' : fmtCost(cost)} />
      </dl>
      <SubAgents
        agents={working}
        onWatch={(id) => {
          selectAgent(id, runId);
          onClose();
        }}
      />
      <button type="button" className="btn sm mt-3 w-full justify-center" disabled={waiting} onClick={onCompact}>
        {waiting ? (isActive(agent) ? 'Compacting before the next step' : 'Compacting') : 'Compact now'}
      </button>
    </>
  );
}

export function ContextMeter({
  runId,
  context,
  busy,
  onCompact,
}: {
  runId: string | null;
  context: RunContext | undefined;
  busy: boolean;
  onCompact: () => void;
}) {
  const [open, setOpen] = useState<false | 'hover' | 'pinned'>(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<CSSProperties>({});

  const later = useCallback((fn: () => void, ms: number) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(fn, ms);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => setOpen(false), [runId]);

  useLayoutEffect(() => {
    if (!open) return;
    const update = () => {
      if (button.current) setPlace(placeAbove(button.current));
    };
    update();
    const composer = button.current?.closest('[data-composer]');
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update);
    if (composer) observer?.observe(composer);
    window.addEventListener('resize', update);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', update);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const at = e.target as Node;
      if (!wrap.current?.contains(at) && !panel.current?.contains(at)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (panel.current?.contains(document.activeElement)) button.current?.focus();
      setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  useEffect(() => {
    if (open === 'pinned') panel.current?.focus();
  }, [open]);

  const agent = context?.agent;
  if (!runId || !context || !agent || !hasContext(agent)) return null;

  const enter = (e: PointerEvent) => {
    if (e.pointerType === 'mouse') later(() => setOpen((o) => o || 'hover'), OPEN_DELAY);
  };
  const leave = (e: PointerEvent) => {
    if (e.pointerType === 'mouse') later(() => setOpen((o) => (o === 'hover' ? false : o)), CLOSE_DELAY);
  };
  // The dialog is at the end of the body, so Tab has to go on from the meter
  const onTab = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Tab') return;
    const items = [...e.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled)')];
    const at = document.activeElement;
    const leaves = e.shiftKey ? at === e.currentTarget || at === items[0] : at === (items.at(-1) ?? e.currentTarget);
    if (!leaves) return;
    if (e.shiftKey) e.preventDefault();
    button.current?.focus();
    setOpen(false);
  };
  const color = TONE_COLOR[contextTone(agent, context.compactAtTokens)];
  const short = contextShort(agent);

  return (
    <div ref={wrap} className="flex-none" onPointerEnter={enter} onPointerLeave={leave}>
      <button
        ref={button}
        type="button"
        aria-label={sharePercent(agent) === null ? `Context: ${contextText(agent)}` : `Context: ${short} used`}
        aria-expanded={!!open}
        aria-haspopup="dialog"
        onClick={() => {
          clearTimeout(timer.current);
          setOpen((o) => (o === 'pinned' ? false : 'pinned'));
        }}
        className={cn(
          'flex h-8 items-center gap-1.5 rounded-lg px-1.5 transition-colors phone:w-8 phone:justify-center phone:px-0',
          open ? 'bg-elev text-text' : 'text-faint hover:bg-elev hover:text-text',
        )}
      >
        <Ring share={contextShare(agent)} color={color} />
        <span
          className="min-w-[3ch] text-right font-mono text-[11px] tabular-nums phone:hidden"
          style={color === TONE_COLOR.normal ? undefined : { color }}
        >
          {short}
        </span>
      </button>
      {open ? createPortal(
        <div
          ref={panel}
          style={place}
          role="dialog"
          aria-label="Context"
          tabIndex={-1}
          onKeyDown={onTab}
          className="fixed z-50 overflow-auto rounded-xl border border-border2 bg-panel p-3.5 text-left shadow-lg"
        >
          <MeterPopover
            runId={runId}
            context={context}
            agent={agent}
            busy={busy}
            onCompact={onCompact}
            onClose={() => setOpen(false)}
          />
        </div>,
        document.body,
      ) : null}
    </div>
  );
}
