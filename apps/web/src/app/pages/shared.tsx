import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import type { Session, Severity } from '@redcell/api-client';
import { sevVar, timeAgo } from '@/lib/format';
import { lastActive } from '@/lib/lastActive';
import { onActivate } from '@/lib/onActivate';
import { useDeleteSession, useSettings, useUpdateSession } from '@/features/hooks';
import { ModelFactsLine } from '@/features/ModelFacts';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { sessionState } from '@/lib/sessionState';
import { runPath, sessionPath } from '../useConsoleRun';
import { APPROVE_PARAM, ASK_PARAM } from '../useJumpToQuestion';
import { useConfirm, type Confirmation } from '@/components/ui/ConfirmDialog';

export { onActivate };

const BAR_SEVERITIES: Severity[] = ['critical', 'high', 'medium', 'low'];

function SevBar({ counts }: { counts: Record<Severity, number> }) {
  const found = BAR_SEVERITIES.filter((s) => counts[s] > 0);
  if (!found.length) {
    return (
      <div className="sevbar">
        <span className="z">·</span>
      </div>
    );
  }
  const text = found.map((s) => `${counts[s]} ${s}`).join(', ');
  return (
    <div className="sevbar" role="img" aria-label={text} data-tip={text}>
      {found.map((s) => (
        <i key={s} style={{ width: `${Math.min(counts[s] * 6 + 2, 44)}px`, background: sevVar(s) }} />
      ))}
    </div>
  );
}

export function sessionHref(s: Session): string {
  const wait = s.waitingForOperator;
  if (!s.waitingRunId) return sessionPath(s.id);
  const path = runPath(s.id, s.waitingRunId);
  if (wait?.kind === 'approval') {
    return wait.eventId ? `${path}&${APPROVE_PARAM}=${encodeURIComponent(wait.eventId)}` : path;
  }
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
  const state = sessionState(s);
  const update = useUpdateSession();
  const remove = useDeleteSession();
  const { data: settings, isPending: settingsPending } = useSettings();
  const archived = s.status === 'archived';
  const planning = s.status === 'planning';
  const usingDefault = !s.model;
  const model = s.model || settings?.llm.model || null;
  const provider = s.model ? s.provider : settings?.llm.provider;
  return (
    <tr className="row" tabIndex={0} onClick={onOpen} onKeyDown={onActivate(onOpen)}>
      <td>
        <div className="name">
          <span className={`sd ${state.dot}`} />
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
        <span
          role="status"
          aria-label={`${s.name} status`}
          className={state.tone ? `status relative ${state.tone}` : 'status relative'}
        >
          <span className="sr-only">{s.name}: </span>
          {state.label}
        </span>
      </td>
      <td data-label="Findings">
        <SevBar counts={s.severityCounts} />
      </td>
      <td className="meta mono" data-label="Targets">
        {s.targets.length || '-'}
      </td>
      <td data-label="Model">
        <div className="phone:text-right">
          {model ? (
            <>
              <span className="model">{model}</span>
              {usingDefault ? (
                <>
                  {' '}
                  <span className="text-[11px] text-faint">(default)</span>
                </>
              ) : null}
              <ModelFactsLine provider={provider} model={model} className="block" />
            </>
          ) : usingDefault && settingsPending ? null : (
            <span className="model">-</span>
          )}
        </div>
      </td>
      <td className="tright meta" data-label="Last active">
        {timeAgo(lastActive(s))}
      </td>
      <td className="tright" data-label="Actions">
        <div className="row-actions flex justify-end gap-3" onClick={(e) => e.stopPropagation()}>
          {planning ? null : (
          <button
            type="button"
            className="font-mono text-[11px] text-faint hover:text-text"
            aria-label={`${archived ? 'Restore' : 'Archive'} ${s.name}`}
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
            aria-label={`Delete ${s.name}`}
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
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const items = () => [...(menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]') ?? [])];

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const focused = document.activeElement;
    if (focused !== buttonRef.current && focused !== document.body) return;
    const target = menuRef.current?.querySelector<HTMLButtonElement>('[aria-checked="true"]') ?? items()[0];
    target?.focus();
  }, [open, options.length]);

  const close = () => {
    setOpen(false);
    buttonRef.current?.focus();
  };

  const onMenuKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const list = items();
    const at = list.indexOf(document.activeElement as HTMLButtonElement);
    const next = {
      ArrowDown: (at + 1) % list.length,
      ArrowUp: (at - 1 + list.length) % list.length,
      Home: 0,
      End: list.length - 1,
    }[e.key];
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === 'Tab') {
      setOpen(false);
    } else if (next !== undefined) {
      e.preventDefault();
      list[next]?.focus();
    }
  };

  const active = options.find((o) => o.value === value);
  return (
    <span className="menu-wrap" ref={ref}>
      <button
        ref={buttonRef}
        type="button"
        className="chip"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && !open) {
            e.preventDefault();
            setOpen(true);
          } else if (e.key === 'Escape' && open) {
            e.preventDefault();
            setOpen(false);
          }
        }}
      >
        {icon && (
          <Icon name="filter" />
        )}
        <span>
          {prefix}
          {active?.label ?? 'All'}
        </span>
        <Icon name="chevronDown" className="caret" />
      </button>
      <div
        ref={menuRef}
        className="menu"
        role="menu"
        aria-label={prefix.replace(/:\s*$/, '')}
        style={{ display: open ? 'block' : 'none' }}
        onKeyDown={onMenuKey}
      >
        {options.map((o) => (
          <button type="button"
            key={o.value}
            role="menuitemradio"
            aria-checked={o.value === value}
            tabIndex={-1}
            className={`menu-item${o.value === value ? ' sel' : ''}`}
            onClick={() => {
              onChange(o.value);
              close();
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
