import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCoverageStats, useElapsed, useEngagementMemories, useRun, useRunControls, useSession } from '@/features/hooks';
import { KIND_PANELS, PANEL_LABELS, SWAPPABLE, useWorkspace, usedPanels, type PanelId } from '@/store/workspace';
import { fmtElapsed, fmtTokens } from '@/lib/format';
import { Dropdown } from '@/components/ui/Dropdown';
import { NewRunDialog } from './NewRunDialog';

function Metric({ k, v }: { k: string; v: string }) {
  return (
    <span className="cmetric">
      <span className="k">{k}</span>
      <span className="v">{v}</span>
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
  const addPanelAsTile = useWorkspace((s) => s.addPanelAsTile);
  const reset = useWorkspace((s) => s.reset);
  const [newRun, setNewRun] = useState(false);
  const { data: memories } = useEngagementMemories(sessionId ?? undefined);

  const deviceAvailable = session?.kind === 'mobile';
  const kindPanels = (session && KIND_PANELS[session.kind]) || null;
  const addable = SWAPPABLE.filter(
    (id) =>
      !usedPanels(tiles).has(id) &&
      (id !== 'device' || deviceAvailable) &&
      (!kindPanels || kindPanels.includes(id)),
  );

  const status = run?.status ?? 'queued';
  const isRunning = status === 'running';
  const canResume = ['paused', 'failed', 'stopped'].includes(status);
  const canStop = status === 'running' || status === 'paused';
  const busy = controls.pause.isPending || controls.resume.isPending || controls.stop.isPending;
  const pillCls = isRunning ? '' : status === 'paused' ? 'paused' : 'stopped';
  const pillTxt = isRunning
    ? `Live · ${run?.phase ?? 'run'}`
    : status === 'paused'
      ? 'Paused'
      : status === 'completed'
        ? 'Completed'
        : status === 'failed'
          ? 'Failed'
          : status === 'stopped'
            ? 'Stopped'
            : 'Queued';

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
      {run && (
        <span className={`pill ${pillCls}`}>
          <span className="d" />
          {pillTxt}
        </span>
      )}
      {memories && memories.length > 0 && (
        <span
          className="pill"
          style={{ background: 'var(--accent-bg)', color: 'var(--accent)', fontSize: 10 }}
          data-tip={`${memories.length} past engagement${memories.length === 1 ? '' : 's'} in memory`}
        >
          <svg viewBox="0 0 24 24" style={{ width: 12, height: 12 }}>
            <path d="M12 2a7 7 0 0 1 4 12.75V17a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1v-2.25A7 7 0 0 1 12 2z" />
          </svg>
          Memory
        </span>
      )}
      <div className="grow" />
      {run && (
        <>
          <Metric k="Elapsed" v={fmtElapsed(elapsed)} />
          <Metric k="Model" v={run.model} />
          {coverage != null && coverage.totalHosts > 0 && (
            <Metric k="Coverage" v={`${coverage.coveragePct}%`} />
          )}
        </>
      )}
      {run && (
        <span className="spend tab">
          {fmtTokens(run.tokens)} tok · <b>${run.costUsd.toFixed(2)}</b>
        </span>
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
      {run && (
        <button type="button" className="btn danger" disabled={busy || !canStop || !runId} onClick={() => runId && controls.stop.mutate(runId)}>
          Stop
        </button>
      )}
      <button type="button" className="btn pri" onClick={() => setNewRun(true)}>
        <svg viewBox="0 0 24 24">
          <path d="M12 5v14M5 12h14" />
        </svg>
        <span className="btn-lbl">New run</span>
      </button>
      <button
        type="button"
        className="btn mobile-hide"
        onClick={() => nav(sessionId ? `/reports?session=${sessionId}` : '/reports')}
      >
        Report
      </button>
      <Dropdown
        align="right"
        width={210}
        options={[
          ...addable.map((id) => ({ value: id, label: `Add ${PANEL_LABELS[id]}` })),
          { value: '__reset', label: 'Reset layout' },
        ]}
        onChange={(v) => (v === '__reset' ? reset() : addPanelAsTile(v as PanelId))}
        trigger={
          <span className="iconbtn mobile-hide" data-tip="Layout & panels">
            <svg viewBox="0 0 24 24">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <path d="M15 4v16" />
            </svg>
          </span>
        }
      />
      <NewRunDialog open={newRun} onClose={() => setNewRun(false)} sessionId={sessionId} />
    </>
  );
}
