import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCoverageStats, useElapsed, useEngagementMemories, useRun, useRunControls, useSession } from '@/features/hooks';
import { KIND_PANELS, PANEL_LABELS, SWAPPABLE, poppedFor, useWorkspace, usedPanels, type PanelId } from '@/store/workspace';
import { openPanelWindow } from '@/lib/popout';
import { useUI } from '@/store/ui';
import { fmtElapsed, fmtTokens } from '@/lib/format';
import { Dropdown } from '@/components/ui/Dropdown';
import { NewRunDialog } from './NewRunDialog';
import { RunSwitcher, runStatusWord } from './RunSwitcher';
import { Icon } from '@/components/ui/Icon';

function RunDetails({ summary, rows }: { summary: string; rows: [string, string][] }) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <span className="menu-wrap mobile-hide" ref={wrapRef}>
      <button
        type="button"
        className="chip tab"
        aria-expanded={open}
        aria-label="Run details"
        onClick={() => setOpen((o) => !o)}
      >
        {summary}
        <Icon name="chevronDown" className="caret" />
      </button>
      <div
        className="menu right"
        role="dialog"
        aria-label="Run details"
        style={{ display: open ? 'block' : 'none', width: 250, padding: '8px 12px' }}
      >
        <dl className="m-0 flex flex-col gap-1.5 text-[12.5px]">
          {rows.map(([k, v]) => (
            <div key={k} className="flex items-baseline justify-between gap-4">
              <dt className="text-faint">{k}</dt>
              <dd className="m-0 truncate text-right text-text tab">{v}</dd>
            </div>
          ))}
        </dl>
      </div>
    </span>
  );
}

export function ConsoleHeader({ sessionId }: { sessionId: string | null }) {
  const nav = useNavigate();
  const { data: session } = useSession(sessionId);
  const runId = session?.activeRunId ?? null;
  const { data: run } = useRun(runId);
  const elapsed = useElapsed(run);
  const controls = useRunControls();
  const { data: coverage } = useCoverageStats(sessionId);
  const tiles = useWorkspace((s) => s.tiles);
  const popped = useWorkspace((s) => s.popped);
  const activeRunId = useUI((s) => s.activeRunId);
  const addPanelAsTile = useWorkspace((s) => s.addPanelAsTile);
  const reset = useWorkspace((s) => s.reset);
  const [newRun, setNewRun] = useState(false);
  const { data: memories } = useEngagementMemories(sessionId ?? undefined);

  const deviceAvailable = session?.kind === 'mobile';
  const kindPanels = (session && KIND_PANELS[session.kind]) || null;
  const addable = SWAPPABLE.filter(
    (id) =>
      !usedPanels(tiles).has(id) &&
      !popped[id] &&
      (id !== 'device' || deviceAvailable) &&
      (!kindPanels || kindPanels.includes(id)),
  );

  const status = run?.status ?? 'queued';
  const isRunning = status === 'running';
  const canResume = ['paused', 'failed', 'stopped'].includes(status);
  const canStop = status === 'running' || status === 'paused';
  const busy = controls.pause.isPending || controls.resume.isPending || controls.stop.isPending;
  const pillCls = isRunning ? '' : status === 'paused' ? 'paused' : 'stopped';
  const pillTxt = isRunning ? (run?.phase ?? 'Live') : runStatusWord(status);

  return (
    <>
      <div className="crumb">
        <b>{session?.name ?? 'Session'}</b>
        {session?.client && (
          <>
            <span className="s">/</span>
            <span className="cl">{session.client}</span>
          </>
        )}
      </div>
      <RunSwitcher sessionId={sessionId} currentRunId={runId} />
      {run && (
        <span className={`pill ${pillCls}`}>
          <span className="d" />
          {pillTxt}
        </span>
      )}
      <div className="grow" />
      {run && (
        <RunDetails
          summary={`${fmtElapsed(elapsed)}  $${run.costUsd.toFixed(2)}`}
          rows={[
            ['Model', run.model],
            ['Elapsed', fmtElapsed(elapsed)],
            ['Tokens', fmtTokens(run.tokens)],
            ['Cost', `$${run.costUsd.toFixed(2)}`],
            ...(coverage != null && coverage.totalHosts > 0
              ? ([['Coverage', `${coverage.coveragePct}%`]] as [string, string][])
              : []),
            ...(memories && memories.length > 0
              ? ([['Memory', `${memories.length} past engagement${memories.length === 1 ? '' : 's'}`]] as [string, string][])
              : []),
          ]}
        />
      )}
      {run && (
        <button type="button"
          className="btn"
          disabled={busy || (!isRunning && !canResume) || !runId}
          onClick={() => runId && (isRunning ? controls.pause.mutate(runId) : controls.resume.mutate(runId))}
        >
          {isRunning ? 'Pause' : 'Resume'}
        </button>
      )}
      {run && canStop && (
        <button type="button" className="btn danger" disabled={busy || !canStop || !runId} onClick={() => runId && controls.stop.mutate(runId)}>
          Stop
        </button>
      )}
      <button type="button" className="btn pri" onClick={() => setNewRun(true)}>
        <Icon name="plus" />
        <span className="btn-lbl">New run</span>
      </button>
      <Dropdown
        align="right"
        width={210}
        options={[
          { value: '__report', label: 'Report' },
          ...addable.map((id) => ({ value: id as string, label: `Add ${PANEL_LABELS[id]}` })),
          ...poppedFor(popped, sessionId).map((id) => ({
            value: `__window:${id}`,
            label: `Go to ${PANEL_LABELS[id]} window`,
          })),
          { value: '__reset', label: 'Reset layout' },
        ]}
        onChange={(v) => {
          if (v === '__report') nav(sessionId ? `/reports?session=${sessionId}` : '/reports');
          else if (v === '__reset') reset();
          else if (!v.startsWith('__window:')) addPanelAsTile(v as PanelId);
          else if (sessionId) {
            const run = activeRunId && activeRunId !== runId ? activeRunId : null;
            openPanelWindow(sessionId, v.slice('__window:'.length) as PanelId, run);
          }
        }}
        trigger={
          <span className="iconbtn mobile-hide" data-tip="Report, panels and layout">
            <Icon name="more" />
          </span>
        }
      />
      <NewRunDialog open={newRun} onClose={() => setNewRun(false)} sessionId={sessionId} />
    </>
  );
}
