import { useEffect, useMemo, useRef } from 'react';
import { useParams } from 'react-router-dom';
import { cn } from '@/lib/cn';
import { useUI } from '@/store/ui';
import { useShellList, useOpenShell, useCloseShell } from '@/features/hooks';
import { useShells } from '@/store/shells';
import { useUrlState } from '@/lib/urlState';
import { disposeTerminal, readTerminalText, reapTerminals } from '@/lib/terminals';
import { defaultShell, isShellClosed, orderShells } from '@/lib/shells';
import { Terminal } from './Terminal';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { Empty, Spinner, StatusDot } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Icon } from '@/components/ui/Icon';
import { Reconnecting } from '@/components/ui/Reconnecting';
import type { Shell, ShellKind } from '@redcell/api-client';

const KIND_TONE: Record<ShellKind, string> = {
  reverse: 'var(--color-accent)',
  tool: 'var(--color-live)',
  interactive: 'var(--color-faint)',
};

function safeFileName(label: string): string {
  return label.trim().replace(/[^a-zA-Z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || 'terminal';
}

export function TerminalsPanel() {
  const { id: routeSession } = useParams();
  const sid = useUI((s) => s.activeSessionId);
  const query = useShellList(sid);
  const { data: shells, isLoading, isFetching } = query;
  const [urlShell, setUrlShell] = useUrlState('terminal', { default: '', history: 'replace' });
  const remembered = useShells((s) => (sid ? s.active[sid] : undefined));
  const remember = useShells((s) => s.setActive);
  const openShell = useOpenShell(sid);
  const closeShell = useCloseShell(sid);
  const [confirm, confirmDialog] = useConfirm();
  const ordered = useMemo(() => orderShells(shells ?? []), [shells]);
  const fallback = defaultShell(ordered);
  const current = ordered.find((s) => s.id === (urlShell || remembered)) ?? fallback;
  const currentId = current?.id;
  const currentClosed = current ? isShellClosed(current) : false;

  const saveOutput = async () => {
    if (!current) return;
    const text = await readTerminalText(current.id);
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${safeFileName(current.label)}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const missingFromUrl = !urlShell && currentId === remembered && currentId !== fallback?.id ? currentId : undefined;

  const awaitingRemembered = isFetching && !!remembered && !ordered.some((s) => s.id === remembered);

  useEffect(() => {
    if (!sid || !currentId) return;
    if (currentId === urlShell || (!urlShell && !awaitingRemembered)) remember(sid, currentId);
  }, [sid, currentId, urlShell, awaitingRemembered, remember]);

  useEffect(() => {
    if (missingFromUrl && routeSession === sid) setUrlShell(missingFromUrl);
  }, [missingFromUrl, routeSession, sid, setUrlShell]);

  useEffect(() => {
    if (!shells) return;
    reapTerminals(shells.map((s) => s.id));
  }, [shells]);

  const shownSession = useRef(sid);
  useEffect(() => {
    shownSession.current = sid;
    return () => {
      shownSession.current = null;
    };
  }, [sid]);

  const select = (id: string) => {
    if (sid) remember(sid, id);
    if (shownSession.current === sid) setUrlShell(id);
  };

  const newTerminal = async () => {
    try {
      const shell = await openShell.mutateAsync(undefined);
      select(shell.id);
    } catch {
      return;
    }
  };

  const closeTab = async (id: string) => {
    try {
      await closeShell.mutateAsync(id);
    } catch {
      return;
    }
    disposeTerminal(id);
    if (!sid || useShells.getState().active[sid] !== id) return;
    remember(sid, null);
    if (shownSession.current === sid) setUrlShell('');
  };

  const askToClose = (shell: Shell) => {
    if (isShellClosed(shell)) {
      void closeTab(shell.id);
      return;
    }
    confirm({
      title: 'Close terminal',
      body: `Close "${shell.label}"? It is removed from this session and its output is deleted. This cannot be undone.`,
      action: 'Close terminal',
      run: () => void closeTab(shell.id),
    });
  };

  const tabBar = (
    <div className="flex flex-none items-center gap-1 overflow-x-auto border-b border-border bg-bg2 px-2 py-1.5">
      {ordered.map((s) => {
        const closed = isShellClosed(s);
        return (
          <div
            key={s.id}
            className={cn(
              'group flex flex-none items-center rounded-[var(--radius)] border font-mono text-xs',
              s.id === currentId
                ? cn('border-border2 bg-panel2', closed ? 'text-muted' : 'text-text')
                : cn('border-transparent hover:bg-panel', closed ? 'text-faint' : 'text-muted'),
            )}
          >
            <button
              type="button"
              aria-pressed={s.id === currentId}
              onClick={() => select(s.id)}
              className="flex items-center gap-2 py-1.5 pl-3 pr-2"
            >
              <StatusDot color={closed ? 'var(--color-faint)' : KIND_TONE[s.kind]} glow={s.status === 'running'} />
              {s.label}
              {closed && <span className="font-mono text-[10px] text-faint">closed</span>}
            </button>
            <button
              type="button"
              data-tip="Close terminal"
              aria-label={`Close ${s.label}`}
              onClick={() => askToClose(s)}
              className="mr-2 rounded p-0.5 text-faint opacity-0 hover:text-accent hover:bg-panel focus-visible:opacity-100 group-hover:opacity-100"
            >
              <Icon name="close" size={12} />
            </button>
          </div>
        );
      })}
      <button type="button"
        onClick={() => void newTerminal()}
        disabled={!sid || openShell.isPending}
        data-tip="New terminal"
        className="ml-1 flex flex-none items-center gap-1 rounded-[var(--radius)] border border-transparent px-2 py-1.5 font-mono text-xs text-muted hover:bg-panel hover:text-text disabled:opacity-40"
      >
        <Icon name="plus" size={13} />
        New
      </button>
      {current && (
        <button
          type="button"
          onClick={() => void saveOutput()}
          data-tip="Save output"
          aria-label="Save output"
          className="ml-auto flex flex-none items-center gap-1 rounded-[var(--radius)] border border-transparent px-2 py-1.5 font-mono text-xs text-muted hover:bg-panel hover:text-text phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)] phone:justify-center"
        >
          <Icon name="download" size={13} />
        </button>
      )}
    </div>
  );

  if (loadFailed(query)) return <LoadError what="the shells" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;

  return (
    <div className="flex h-full flex-col">
      {tabBar}
      {currentClosed && (
        <div className="flex-none px-3 py-1.5 text-[11px] text-faint">
          This shell is closed and no longer takes input.
        </div>
      )}
      {current ? <Reconnecting link={`shell:${current.id}`} /> : null}
      <div className="min-h-0 flex-1">
        {current ? (
          <Terminal
            key={current.id}
            shellId={current.id}
            sessionId={current.sessionId}
            prompt={current.kind === 'reverse' ? 'root@target' : 'operator@kali'}
            buffer={current.buffer}
            bufferEnd={current.bufferEnd}
            bufferStream={current.bufferStream}
            closed={currentClosed}
          />
        ) : (
          <Empty>No shells open. Start one with New, or the agent opens them during a run.</Empty>
        )}
      </div>
      {confirmDialog}
    </div>
  );
}
