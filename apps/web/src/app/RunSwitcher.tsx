import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import type { Run, RunStatus } from '@redcell/api-client';
import { useRuns, useSetActiveRun } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';
import { shortDate } from '@/lib/format';
import { runConflictMessage } from '@/lib/errors';

const STATUS_WORDS: Record<RunStatus, string> = {
  running: 'Live',
  paused: 'Paused',
  completed: 'Completed',
  failed: 'Failed',
  stopped: 'Stopped',
  queued: 'Queued',
  planning: 'Planning',
};

export function runStatusWord(status: RunStatus | undefined): string {
  return STATUS_WORDS[status ?? 'queued'] ?? 'Queued';
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

function RunMeta({ run }: { run: Run }) {
  const parts = [runStatusWord(run.status), shortDate(run.startedAt)];
  if (run.findingCount) parts.push(plural(run.findingCount, 'finding'));
  if (run.messageCount) parts.push(plural(run.messageCount, 'message'));
  return (
    <span className="flex gap-2 text-[11px] text-faint">
      {parts.filter(Boolean).map((p) => (
        <span key={p}>{p}</span>
      ))}
    </span>
  );
}

export function RunSwitcher({ sessionId, currentRunId }: { sessionId: string | null; currentRunId: string | null }) {
  const { data: allRuns } = useRuns(sessionId);
  const runs = allRuns?.filter((r) => r.kind !== 'planning');
  const setActive = useSetActiveRun();
  const setUiRun = useUI((s) => s.setActiveRun);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const items = (): HTMLButtonElement[] =>
    Array.from(menuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]') ?? []);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    const menu = menuRef.current;
    const target =
      menu?.querySelector<HTMLButtonElement>('[aria-checked="true"]') ??
      menu?.querySelector<HTMLButtonElement>('[role="menuitemradio"]');
    target?.focus();
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  if (!sessionId || !runs || runs.length === 0) return null;

  const current = runs.find((r) => r.id === currentRunId);

  const close = () => {
    setOpen(false);
    btnRef.current?.focus();
  };

  const choose = (run: Run) => {
    close();
    if (run.id === currentRunId || setActive.isPending) return;
    setActive.mutate(
      { sessionId, runId: run.id },
      {
        onSuccess: () => setUiRun(run.id),
        onError: (err) => toast(runConflictMessage(err) ?? 'Could not switch to that run', 'error'),
      },
    );
  };

  const onMenuKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const list = items();
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === 'Tab') {
      setOpen(false);
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      list[(i + 1) % list.length]?.focus();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      list[(i - 1 + list.length) % list.length]?.focus();
    } else if (e.key === 'Home') {
      e.preventDefault();
      list[0]?.focus();
    } else if (e.key === 'End') {
      e.preventDefault();
      list[list.length - 1]?.focus();
    }
  };

  return (
    <span className="menu-wrap" ref={wrapRef}>
      <button
        ref={btnRef}
        type="button"
        className="chip"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Run: ${current?.name ?? 'select a run'}`}
        disabled={setActive.isPending}
        onClick={() => setOpen((o) => !o)}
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
        <span className="max-w-[180px] truncate">{current?.name ?? 'Select a run'}</span>
        <Icon name="chevronDown" className="caret" />
      </button>
      <div
        ref={menuRef}
        className="menu"
        role="menu"
        aria-label="Runs in this session"
        style={{ display: open ? 'block' : 'none', width: 290 }}
        onKeyDown={onMenuKey}
      >
        <div className="max-h-80 overflow-auto">
          {runs.map((r) => {
            const sel = r.id === currentRunId;
            return (
              <button
                type="button"
                key={r.id}
                role="menuitemradio"
                aria-checked={sel}
                tabIndex={-1}
                className={`menu-item${sel ? ' sel' : ''}`}
                onClick={() => choose(r)}
              >
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate">{r.name}</span>
                  <RunMeta run={r} />
                </span>
                <span className="ck">
                  <Icon name="check" size={13} />
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </span>
  );
}
