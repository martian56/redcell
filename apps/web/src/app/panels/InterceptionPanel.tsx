import { useState } from 'react';
import { useUI } from '@/store/ui';
import { oneOf, useUrlState } from '@/lib/urlState';
import {
  useInterceptionRules,
  useInterceptionEvents,
  useCreateInterceptionRule,
  useDeleteInterceptionRule,
  useDecideInterceptionEvent,
} from '@/features/hooks';
import { TimeAgo } from '@/components/ui/TimeAgo';
import { cn } from '@/lib/cn';
import { Button, Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Select } from '@/components/ui/Dropdown';
import type { InterceptionAction, InterceptionEvent, InterceptionPatternType } from '@redcell/api-client';
import { CallArguments, argumentText } from './interceptionArgs';

const TAB_IDS = ['pending', 'rules', 'history'] as const;
type Tab = (typeof TAB_IDS)[number];

const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

const STATUS_TONE: Record<string, string> = {
  pending: 'var(--color-accent)',
  approved: 'var(--color-live)',
  denied: 'var(--color-crit)',
  timeout: 'var(--color-faint)',
};

const ACTION_TONE: Record<string, string> = {
  pause: 'var(--color-accent)',
  allow: 'var(--color-live)',
  deny: 'var(--color-crit)',
};

function FieldName({ children }: { children: string }) {
  return <span className="sr-only phone:hidden">{children}: </span>;
}

function PendingRow({ sessionId, event }: { sessionId: string; event: InterceptionEvent }) {
  const { decide, isDeciding } = useDecideInterceptionEvent(sessionId, event.id);
  const send = (status: 'approved' | 'denied', approveToolForRun = false) =>
    decide.mutate(
      approveToolForRun
        ? { status, decidedBy: 'human', approveToolForRun: true }
        : { status, decidedBy: 'human' },
    );

  return (
    <tr className="border-b border-border align-top hover:bg-panel2">
      <td className="px-3 py-2 font-mono text-text" data-label="Tool"><FieldName>Tool</FieldName>{event.toolName}</td>
      <td className="min-w-0 px-3 py-2 font-mono text-[11px] panel-card-stack panel-card-val" data-label="Arguments">
        <FieldName>Arguments</FieldName>
        <CallArguments args={event.arguments} />
      </td>
      <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="Rule">
        <FieldName>Rule</FieldName>
        {event.ruleId ? event.ruleId.slice(0, 12) : 'supervised'}
      </td>
      <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="When">
        <FieldName>When</FieldName>
        <TimeAgo iso={event.createdAt} />
      </td>
      <td className="px-3 py-2 panel-card-actions">
        <span className="flex flex-wrap items-center gap-1.5">
          <Button
            variant="primary"
            className="h-6 px-2 text-[10px]"
            disabled={isDeciding}
            aria-busy={isDeciding}
            onClick={() => send('approved')}
          >
            Approve
          </Button>
          <Button
            variant="default"
            className="h-6 px-2 text-[10px]"
            disabled={isDeciding}
            aria-busy={isDeciding}
            data-tip={`Auto-approve ${event.toolName} calls for the rest of this run`}
            onClick={() => send('approved', true)}
          >
            Approve all of this kind for this run
          </Button>
          <Button
            variant="danger"
            className="h-6 px-2 text-[10px]"
            disabled={isDeciding}
            aria-busy={isDeciding}
            onClick={() => send('denied')}
          >
            Deny
          </Button>
        </span>
      </td>
    </tr>
  );
}

function PendingTab({ sessionId }: { sessionId: string }) {
  const query = useInterceptionEvents(sessionId, 'pending');
  const { data, isLoading } = query;

  if (loadFailed(query)) return <LoadError what="the pending interceptions" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!data || data.length === 0) return <Empty>No pending interceptions.</Empty>;

  return (
    <table className="w-full border-collapse text-xs tbl-cards panel-cards interception-pending-cards">
      <thead>
        <tr>
          <th className={th}>Tool</th>
          <th className={th}>Arguments</th>
          <th className={th}>Rule</th>
          <th className={th}>When</th>
          <th className={th}>Actions</th>
        </tr>
      </thead>
      <tbody>
        {data.map((ev) => <PendingRow key={ev.id} sessionId={sessionId} event={ev} />)}
      </tbody>
    </table>
  );
}

function RulesTab({ sessionId }: { sessionId: string }) {
  const query = useInterceptionRules(sessionId);
  const { data, isLoading } = query;
  const createRule = useCreateInterceptionRule();
  const deleteRule = useDeleteInterceptionRule();

  const [pattern, setPattern] = useState('');
  const [patternType, setPatternType] = useState<InterceptionPatternType>('literal');
  const [toolFilter, setToolFilter] = useState('');
  const [action, setAction] = useState<InterceptionAction>('pause');

  const handleAdd = () => {
    if (!pattern.trim()) return;
    createRule.mutate(
      {
        sessionId,
        input: {
          pattern: pattern.trim(),
          patternType,
          toolFilter: toolFilter.trim() || undefined,
          action,
        },
      },
      {
        onSuccess: () => {
          setPattern((current) => (current === pattern ? '' : current));
          setToolFilter((current) => (current === toolFilter ? '' : current));
        },
      },
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none flex-wrap items-end gap-2 border-b border-border bg-bg2 px-3 py-2">
        <div className="flex flex-col gap-1">
          <span className="font-mono text-[9px] uppercase text-faint">Pattern</span>
          <input
            value={pattern}
            onChange={(e) => setPattern(e.target.value)}
            placeholder="e.g. nmap, rm -rf, .sql"
            className="h-7 w-40 rounded-[var(--radius)] border border-border bg-panel px-2 font-mono text-xs text-text placeholder:text-faint"
          />
        </div>
        <div className="flex flex-col gap-1">
          <span className="font-mono text-[9px] uppercase text-faint">Type</span>
          <div className="w-24">
            <Select
              value={patternType}
              onChange={(v) => setPatternType(v as InterceptionPatternType)}
              className="!h-7 !py-0 !text-[11px]"
              options={[
                { value: 'literal', label: 'Literal' },
                { value: 'regex', label: 'Regex' },
                { value: 'prefix', label: 'Prefix' },
              ]}
            />
          </div>
        </div>
        <div className="flex flex-col gap-1">
          <span className="font-mono text-[9px] uppercase text-faint">Tool</span>
          <input
            value={toolFilter}
            onChange={(e) => setToolFilter(e.target.value)}
            placeholder="any"
            className="h-7 w-28 rounded-[var(--radius)] border border-border bg-panel px-2 font-mono text-xs text-text placeholder:text-faint"
          />
        </div>
        <div className="flex flex-col gap-1">
          <span className="font-mono text-[9px] uppercase text-faint">Action</span>
          <div className="w-24">
            <Select
              value={action}
              onChange={(v) => setAction(v as InterceptionAction)}
              className="!h-7 !py-0 !text-[11px]"
              options={[
                { value: 'pause', label: 'Pause' },
                { value: 'allow', label: 'Allow' },
                { value: 'deny', label: 'Deny' },
              ]}
            />
          </div>
        </div>
        <Button
          variant="primary"
          className="h-7 px-3 text-[11px]"
          disabled={createRule.isPending}
          onClick={handleAdd}
        >
          + Add rule
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {loadFailed(query) ? (
          <LoadError what="the rules" onRetry={query.refetch} />
        ) : isLoading ? (
          <div className="grid h-full place-items-center"><Spinner /></div>
        ) : !data || data.length === 0 ? (
          <Empty>No interception rules configured.</Empty>
        ) : (
          <table className="w-full border-collapse text-xs tbl-cards panel-cards">
            <thead>
              <tr>
                <th className={th}>Pattern</th>
                <th className={th}>Type</th>
                <th className={th}>Tool</th>
                <th className={th}>Action</th>
                <th className={th}>Created</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {data.map((rule) => (
                <tr key={rule.id} className="border-b border-border hover:bg-panel2">
                  <td className="px-3 py-2 font-mono text-text" data-label="Pattern">{rule.pattern}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-muted" data-label="Type">{rule.patternType}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-muted" data-label="Tool">{rule.toolFilter || '*'}</td>
                  <td className="px-3 py-2" data-label="Action">
                    <span
                      className="rounded-[4px] px-2 py-0.5 font-mono text-[10px] font-bold uppercase"
                      style={{
                        color: ACTION_TONE[rule.action],
                        backgroundColor: `color-mix(in srgb, ${ACTION_TONE[rule.action]} 16%, transparent)`,
                      }}
                    >
                      {rule.action}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="Created"><TimeAgo iso={rule.createdAt} /></td>
                  <td className="px-3 py-2 panel-card-actions">
                    <Button
                      variant="ghost"
                      className="h-6 px-2 text-[10px] text-faint hover:text-crit"
                      onClick={() => deleteRule.mutate({ sessionId, ruleId: rule.id })}
                    >
                      Delete
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

const HISTORY_ARGS_MAX_CHARS = 120;
const HISTORY_ARGS_MAX_LINES = 3;

function isLongArguments(args: Record<string, unknown>): boolean {
  const entries = Object.entries(args);
  if (entries.length === 0) return false;
  let lines = 0;
  let chars = 0;
  for (const [name, value] of entries) {
    const text = argumentText(value);
    lines += 1 + text.split('\n').length;
    chars += name.length + text.length;
    if (lines > HISTORY_ARGS_MAX_LINES || chars > HISTORY_ARGS_MAX_CHARS) return true;
  }
  return false;
}

function HistoryArguments({ args }: { args: Record<string, unknown> }) {
  const [open, setOpen] = useState(false);
  const long = isLongArguments(args);

  return (
    <div className="min-w-0">
      <div
        className={cn(
          long &&
            !open &&
            'line-clamp-3 max-h-[3.6rem] overflow-hidden [mask-image:linear-gradient(to_bottom,black_65%,transparent)]',
        )}
      >
        <CallArguments args={args} />
      </div>
      {long && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className="mt-1 inline-flex items-center font-sans text-[11px] text-faint transition-colors hover:text-text phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)] phone:text-[12px]"
        >
          {open ? 'Show less' : 'Show all'}
        </button>
      )}
    </div>
  );
}

function HistoryTab({ sessionId }: { sessionId: string }) {
  const query = useInterceptionEvents(sessionId);
  const { data, isLoading } = query;

  if (loadFailed(query)) return <LoadError what="the past decisions" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;

  const resolved = (data || []).filter((e) => e.status !== 'pending');
  if (resolved.length === 0) return <Empty>No past interception decisions.</Empty>;

  return (
    <table className="w-full border-collapse text-xs tbl-cards panel-cards">
      <thead>
        <tr>
          <th className={th}>Tool</th>
          <th className={th}>Arguments</th>
          <th className={th}>Status</th>
          <th className={th}>Decided by</th>
          <th className={th}>When</th>
        </tr>
      </thead>
      <tbody>
        {resolved.map((ev) => (
          <tr key={ev.id} className="border-b border-border align-top hover:bg-panel2">
            <td className="px-3 py-2 font-mono text-text" data-label="Tool">{ev.toolName}</td>
            <td
              className="min-w-0 max-w-[420px] px-3 py-2 font-mono text-[11px] panel-card-stack panel-card-val"
              data-label="Arguments"
            >
              <HistoryArguments args={ev.arguments} />
            </td>
            <td className="px-3 py-2" data-label="Status">
              <span
                className="rounded-[4px] px-2 py-0.5 font-mono text-[10px] font-bold uppercase"
                style={{
                  color: STATUS_TONE[ev.status] || 'var(--color-faint)',
                  backgroundColor: `color-mix(in srgb, ${STATUS_TONE[ev.status] || 'var(--color-faint)'} 16%, transparent)`,
                }}
              >
                {ev.status}
              </span>
            </td>
            <td className="px-3 py-2 font-mono text-[11px] text-muted" data-label="Decided by">{ev.decidedBy || '-'}</td>
            <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="When">
              {ev.decidedAt ? <TimeAgo iso={ev.decidedAt} /> : '-'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function InterceptionPanel() {
  const sessionId = useUI((s) => s.activeSessionId);
  const [tab, setTab] = useUrlState<Tab>('interception', { default: 'pending', parse: oneOf(TAB_IDS), history: 'replace' });

  if (!sessionId) return <Empty>Select a session.</Empty>;

  const tabs: { key: Tab; label: string }[] = [
    { key: 'pending', label: 'Pending' },
    { key: 'rules', label: 'Rules' },
    { key: 'history', label: 'History' },
  ];

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none items-center gap-1 border-b border-border bg-bg2 px-3 py-1.5">
        <span className="mr-2 font-mono text-[10px] uppercase tracking-wider text-faint">
          Interception
        </span>
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={cn(
              'rounded-[var(--radius)] px-2.5 py-1 font-mono text-[11px] transition-colors',
              tab === t.key
                ? 'bg-elev text-text'
                : 'text-muted hover:bg-elev/50 hover:text-text',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {tab === 'pending' && <PendingTab sessionId={sessionId} />}
        {tab === 'rules' && <RulesTab sessionId={sessionId} />}
        {tab === 'history' && <HistoryTab sessionId={sessionId} />}
      </div>
    </div>
  );
}
