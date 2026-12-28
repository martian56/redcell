import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import type { Session, Severity } from '@redcell/api-client';
import { sevVar, timeAgo } from '@/lib/format';
import { useDeleteSession, useUpdateSession } from '@/features/hooks';
import { ModelFactsLine } from '@/features/ModelFacts';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { runPath, sessionPath } from '../useConsoleRun';
import { ASK_PARAM } from '../useJumpToQuestion';
import { useConfirm, type Confirmation } from '@/components/ui/ConfirmDialog';

export function onActivate(fn: () => void) {
  return (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      fn();
    }
  };
}

export function sevBar(counts: Record<Severity, number>) {
  const bars = (['critical', 'high', 'medium', 'low'] as Severity[])
    .filter((s) => counts[s] > 0)
    .map((s) => (
      <i key={s} style={{ width: `${Math.min(counts[s] * 6 + 2, 44)}px`, background: sevVar(s) }} />
    ));
  return bars.length ? bars : <span className="z">·</span>;
}

export function sessionHref(s: Session): string {
  const wait = s.waitingForOperator;
  if (!s.waitingRunId) return sessionPath(s.id);
  const path = runPath(s.id, s.waitingRunId);
  return wait?.messageId ? `${path}&${ASK_PARAM}=${encodeURIComponent(wait.messageId)}` : path;
}

export function SessionRow({ s, onOpen }: { s: Session; onOpen: () => void }) {
  const [confirm, confirmDialog] = useConfirm();
  return (
    <>
      <SessionCells s={s} onOpen={onOpen} confirm={confirm} />
      {confirmDialog}
    </>
  );
}

function SessionCells({
  s,
  onOpen,
  confirm,
}: {
  s: Session;
  onOpen: () => void;
  confirm: (confirmation: Confirmation) => void;
}) {
  const waiting = !!s.waitingRunId;
  const dot = waiting ? 'waiting' : s.status === 'active' ? 'live' : 'done';
  const update = useUpdateSession();
  const remove = useDeleteSession();
  const archived = s.status === 'archived';
  const planning = s.status === 'planning';
  return (
    <tr className="row" tabIndex={0} onClick={onOpen} onKeyDown={onActivate(onOpen)}>
      <td>
        <div className="name">
          <span className={`sd ${dot}`} />
          <span>
            <span className="nn">{s.name}</span>
            {s.client ? <span className="cl"> / {s.client}</span> : null}
          </span>
        </div>
      </td>
      <td data-label="Type">
        <span className="kind" style={{ textTransform: 'capitalize' }}>
          {s.kind}
        </span>
      </td>
      <td data-label="Status">
        {waiting ? (
          <span className="status waiting">Waiting for you</span>
        ) : (
          <span className={`status${s.status === 'active' ? ' live' : ''}`} style={{ textTransform: 'capitalize' }}>
            {s.status}
          </span>
        )}
      </td>
      <td data-label="Findings">
        <div className="sevbar">{sevBar(s.severityCounts)}</div>
      </td>
      <td className="meta mono" data-label="Targets">
        {s.targets.length || '-'}
      </td>
      <td data-label="Model">
        <span className="model">{s.model ?? '-'}</span>
        {s.model ? <ModelFactsLine provider={s.provider} model={s.model} className="block" /> : null}
      </td>
      <td className="tright meta" data-label="Last active">
        {timeAgo(s.createdAt)}
      </td>
      <td className="tright" data-label="Actions">
        <div className="flex justify-end gap-3" onClick={(e) => e.stopPropagation()}>
          {planning ? null : (
          <button
            type="button"
            className="font-mono text-[11px] text-faint hover:text-text"
            data-tip={archived ? 'Restore to active' : 'Archive session'}
            onClick={(e) => {
              e.stopPropagation();
              update.mutate(
                { id: s.id, input: { status: archived ? 'active' : 'archived' } },
                {
                  onError: (err) =>
                    toast(errorDetail(err) ?? `Could not ${archived ? 'restore' : 'archive'} the session.`, 'error'),
                },
              );
            }}
          >
            {archived ? 'Restore' : 'Archive'}
          </button>
          )}
          <button
            type="button"
            className="font-mono text-[11px] text-faint hover:text-[color:var(--crit)]"
            data-tip="Delete session"
            onClick={(e) => {
              e.stopPropagation();
              confirm({
                title: 'Delete session',
                body: `Delete session "${s.name}"? This cannot be undone.`,
                action: 'Delete',
                run: () => remove.mutate(s.id),
              });
            }}
          >
            Delete
          </button>
        </div>
      </td>
    </tr>
  );
}

interface Opt {
  value: string;
  label: string;
}

export function FilterMenu({
  prefix,
  value,
  options,
  onChange,
  icon,
}: {
  prefix: string;
  value: string;
  options: Opt[];
  onChange: (v: string) => void;
  icon?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, []);
  const active = options.find((o) => o.value === value);
  return (
    <span className="menu-wrap" ref={ref}>
      <button type="button" className="chip" onClick={() => setOpen((v) => !v)}>
        {icon && (
          <Icon name="filter" />
        )}
        <span>
          {prefix}
          {active?.label ?? 'All'}
        </span>
        <Icon name="chevronDown" className="caret" />
      </button>
      <div className="menu" style={{ display: open ? 'block' : 'none' }}>
        {options.map((o) => (
          <button type="button"
            key={o.value}
            className={`menu-item${o.value === value ? ' sel' : ''}`}
            onClick={() => {
              onChange(o.value);
              setOpen(false);
            }}
          >
            {o.label}
            <span className="ck"><Icon name="check" size={13} /></span>
          </button>
        ))}
      </div>
    </span>
  );
}
