import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { Agent, Decision, EventMsg, Finding } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { copyText } from '@/lib/clipboard';
import { fmtCost, fmtDuration, fmtShort, hhmmss, sevVar } from '@/lib/format';
import { eventText } from '@/lib/plan';
import { parseCompaction } from '@/lib/compaction';
import { GROUP_LABEL, GROUP_TONE, agentSeconds, callsText, findingsText, groupOf, isActive } from '@/features/agents';
import { buildTimeline, stepTitle, type TimelineRow } from '@/features/agentTimeline';
import { STEPS_MAX, STEPS_PAGE, useAgentActivity, useAgentFindings } from '@/features/contextHooks';
import { usePlan } from '@/features/hooks';
import { agentTokens, contextText, hasContext, sharePercent, timesCompacted } from '@/features/usage';
import { Spinner, StatusDot } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';
import { CompactionNoteRow } from '../chat/CompactionNote';
import { ContextBar } from './ContextUse';

const PREVIEW_LINES = 8;
const PREVIEW_CHARS = 700;

const OUTCOME: Record<Decision['outcome'], { label: string; tone: string }> = {
  pending: { label: 'Running', tone: 'var(--color-accent)' },
  ok: { label: '', tone: 'var(--color-faint)' },
  error: { label: 'Failed', tone: 'var(--color-crit)' },
  blocked: { label: 'Blocked', tone: 'var(--color-med)' },
  interrupted: { label: 'Interrupted', tone: 'var(--color-med)' },
};

export function previewOf(output: string): { text: string; cut: boolean } {
  const lines = output.split('\n');
  const text = lines.slice(0, PREVIEW_LINES).join('\n').slice(0, PREVIEW_CHARS);
  return { text, cut: text.length < output.length };
}

function OutputCopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  return (
    <button
      type="button"
      aria-label={copied ? 'Copied' : 'Copy output'}
      className="absolute right-1 top-1 flex h-6 w-6 items-center justify-center rounded text-faint transition-colors hover:bg-elev hover:text-text phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)]"
      onClick={() => {
        void copyText(text).then((ok) => {
          if (!ok) return;
          setCopied(true);
          if (timer.current) clearTimeout(timer.current);
          timer.current = setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? (
        <Icon name="check" className="h-3.5 w-3.5 text-accent" />
      ) : (
        <Icon name="copy" className="h-3.5 w-3.5" />
      )}
    </button>
  );
}

function Output({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const { text: short, cut } = previewOf(text);
  return (
    <div className="relative mt-1.5 rounded-[6px] border border-border bg-bg2">
      <OutputCopyButton text={text} />
      <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap break-words py-2 pl-2.5 pr-9 font-mono text-[11px] leading-relaxed text-muted phone:min-h-[calc(var(--rc-tap-min)+8px)] phone:pr-[calc(var(--rc-tap-min)+8px)]">
        {open ? text : short}
      </pre>
      {cut ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className="w-full border-t border-border px-2.5 py-1 text-left text-[11px] text-faint hover:text-text phone:py-2"
        >
          {open ? 'Show less' : 'Show all output'}
        </button>
      ) : null}
    </div>
  );
}

function Stamp({ ts }: { ts: string }) {
  return <span className="flex-none font-mono text-[10.5px] tabular-nums text-faint">{hhmmss(ts)}</span>;
}

function Step({ step }: { step: Decision }) {
  const outcome = OUTCOME[step.outcome] ?? OUTCOME.ok;
  const report = step.tool === 'report';
  return (
    <li data-step={step.id}>
      {step.rationale ? (
        <p className="mb-1 whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-text">{step.rationale}</p>
      ) : null}
      <div className="flex items-baseline gap-2">
        <span className="min-w-0 flex-1 break-words font-mono text-[11.5px] leading-relaxed text-muted [overflow-wrap:anywhere]">
          {report ? 'Report' : stepTitle(step)}
        </span>
        {outcome.label ? (
          <span className="flex-none text-[11px]" style={{ color: outcome.tone }}>
            {outcome.label}
          </span>
        ) : null}
        <Stamp ts={step.ts} />
      </div>
      {step.resultSummary ? (
        report ? (
          <p className="mt-1 whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-text">{step.resultSummary}</p>
        ) : (
          <Output text={step.resultSummary} />
        )
      ) : null}
    </li>
  );
}

function EventRow({ event }: { event: EventMsg }) {
  const note = parseCompaction(event);
  if (note) {
    return (
      <li>
        <CompactionNoteRow note={note} inline />
      </li>
    );
  }
  return (
    <li className="flex items-baseline gap-2">
      <span
        className={cn(
          'min-w-0 flex-1 whitespace-pre-wrap break-words text-[11.5px] leading-relaxed',
          event.type === 'thought' ? 'text-text' : event.type === 'error' ? 'text-crit' : 'text-faint',
          event.type === 'tool' && 'font-mono text-muted',
        )}
      >
        {eventText(event)}
      </span>
      <Stamp ts={event.ts} />
    </li>
  );
}

function Header({
  agent,
  now,
  findings,
  onFinding,
}: {
  agent: Agent;
  now: number;
  findings: Finding[];
  onFinding: (id: string) => void;
}) {
  const { data: plan } = usePlan(agent.objectiveId ? agent.runId : null);
  const task = plan?.find((t) => t.id === agent.objectiveId);
  const group = groupOf(agent.status);
  const seconds = agentSeconds(agent, now);
  const percent = sharePercent(agent);
  const facts = [
    agentTokens(agent) ? `${fmtShort(agent.inputTokens ?? 0)} in, ${fmtShort(agent.outputTokens ?? 0)} out` : '',
    agent.costUsd ? fmtCost(agent.costUsd) : '',
    callsText(agent),
    findings.length ? '' : findingsText(agent),
  ].filter(Boolean);
  return (
    <header className="flex-none border-b border-border bg-bg2 px-3.5 py-3">
      <div className="flex items-center gap-2">
        <StatusDot color={GROUP_TONE[group]} className="flex-none" />
        <h2 className="min-w-0 truncate font-mono text-[13px] font-semibold text-text">{agent.name}</h2>
        <span className="flex-none text-[11.5px] text-muted">{GROUP_LABEL[group]}</span>
        <span className="ml-auto flex-none font-mono text-[11px] tabular-nums text-faint">
          {seconds === null ? '' : fmtDuration(seconds)}
        </span>
      </div>
      {agent.objective ? <p className="mt-1.5 text-[12.5px] leading-relaxed text-text">{agent.objective}</p> : null}
      {task ? <p className="mt-0.5 text-[11.5px] text-faint">Plan task: {task.title}</p> : null}
      {hasContext(agent) ? (
        <div className="mt-2.5">
          <div className="flex items-baseline justify-between gap-3 text-[11.5px] text-muted">
            <span>
              Context: {contextText(agent)}
              {agent.compactions ? `. ${timesCompacted(agent.compactions)}` : ''}
            </span>
            <span className="font-mono tabular-nums">{percent === null ? '' : `${percent}%`}</span>
          </div>
          {percent === null ? null : <ContextBar agent={agent} className="mt-1.5" />}
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-0.5 font-mono text-[11px] tabular-nums text-faint">
        {facts.map((f) => (
          <span key={f}>{f}</span>
        ))}
        {agent.model ? <span className="min-w-0 truncate">{agent.model}</span> : null}
      </div>
      {agent.outcome && !isActive(agent) ? (
        <p
          className={cn(
            'mt-2 max-h-32 overflow-auto whitespace-pre-wrap break-words text-[12.5px] leading-relaxed',
            group === 'failed' ? 'text-crit' : 'text-text',
          )}
        >
          {agent.outcome}
        </p>
      ) : null}
      {findings.length ? (
        <ul className="-mx-1.5 mt-2" aria-label="Findings of this agent">
          {findings.map((f) => (
            <li key={f.id}>
              <button
                type="button"
                onClick={() => onFinding(f.id)}
                className="flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-[12px] text-text hover:bg-elev"
              >
                <span className="h-2 w-2 flex-none rounded-[2px]" style={{ backgroundColor: sevVar(f.severity) }} />
                <span className="min-w-0 flex-1 truncate">{f.title}</span>
                <span className="flex-none text-[11px] text-faint">{f.severity}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </header>
  );
}

const rowKey = (row: TimelineRow) => `${row.kind}-${row.id}`;

export function AgentWatch({
  agent,
  now,
  findings,
  onFinding,
}: {
  agent: Agent;
  now: number;
  findings: Finding[];
  onFinding: (id: string) => void;
}) {
  const [limit, setLimit] = useState(STEPS_PAGE);
  const { steps, events, loading, more } = useAgentActivity(agent, limit);
  const rows = useMemo(() => buildTimeline(agent, steps, events), [agent, steps, events]);
  const mine = useAgentFindings(agent, findings);
  const active = isActive(agent);
  const scroller = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);
  const last = rows.at(-1);
  const tail = `${rows.length}:${last ? rowKey(last) : ''}:${last?.kind === 'step' ? last.step.outcome : ''}`;

  const toTail = useCallback(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, []);
  useLayoutEffect(() => {
    if (following) toTail();
  }, [tail, following, toTail]);
  useEffect(() => {
    const el = scroller.current;
    if (!el || !following || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(toTail);
    observer.observe(el);
    return () => observer.disconnect();
  }, [following, toTail]);

  return (
    <section className="flex h-full flex-col" aria-label={`Activity of ${agent.name}`}>
      <Header agent={agent} now={now} findings={mine} onFinding={onFinding} />
      <div className="relative min-h-0 flex-1">
        <div
          ref={scroller}
          data-testid="agent-timeline"
          className="h-full overflow-auto px-3.5 py-3"
          onScroll={(e) => {
            const el = e.currentTarget;
            setFollowing(el.scrollHeight - el.scrollTop - el.clientHeight < 48);
          }}
        >
          {more ? (
            <button
              type="button"
              className="mb-3 text-[12px] text-faint hover:text-text"
              onClick={() => {
                setFollowing(false);
                setLimit((n) => Math.min(STEPS_MAX, n + STEPS_PAGE));
              }}
            >
              Show earlier steps
            </button>
          ) : null}
          {rows.length ? (
            <ol className="flex flex-col gap-3.5">
              {rows.map((row) =>
                row.kind === 'step' ? <Step key={rowKey(row)} step={row.step} /> : <EventRow key={rowKey(row)} event={row.event} />,
              )}
            </ol>
          ) : loading ? (
            <div className="grid place-items-center py-8">
              <Spinner />
            </div>
          ) : (
            <p className="py-6 text-center text-[12px] text-faint">
              {active ? 'Nothing yet. Steps show up here as the agent works.' : 'No steps were recorded for this agent.'}
            </p>
          )}
        </div>
        {!following && active ? (
          <button
            type="button"
            onClick={() => {
              setFollowing(true);
              toTail();
            }}
            className="absolute bottom-3 left-1/2 inline-flex h-7 -translate-x-1/2 items-center gap-1.5 rounded-full border border-border2 bg-panel px-3 text-[11.5px] text-muted shadow-lg hover:text-text"
          >
            <Icon name="chevronDown" size={12} />
            Follow live
          </button>
        ) : null}
      </div>
    </section>
  );
}
