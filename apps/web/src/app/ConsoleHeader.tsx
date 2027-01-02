import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  useCoverageStats,
  useElapsed,
  useEngagementMemories,
  useModelFacts,
  useRun,
  useRunControls,
  useRuns,
  useSession,
} from '@/features/hooks';
import { PANEL_LABELS, SWAPPABLE, panelsFor, poppedFor, useWorkspace, usedPanels, type PanelId } from '@/store/workspace';
import { openPanelWindow } from '@/lib/popout';
import { useUI } from '@/store/ui';
import { fmtCost, fmtElapsed, fmtTokens, timeAgo } from '@/lib/format';
import { Dropdown } from '@/components/ui/Dropdown';
import { ModelFactsLine } from '@/features/ModelFacts';
import { costUnknown } from '@/lib/modelMeta';
import { phaseLabel } from '@/lib/phases';
import { NewRunDialog } from './NewRunDialog';
import { useStartRun } from './session/useStartRun';
import { VPN_WORD, VpnDetails, useSessionVpn } from './session/VpnDetails';
import { RunSwitcher, runStatusWord } from './RunSwitcher';
import { liveRunOf } from './useConsoleRun';
import { useJumpToApproval, useJumpToQuestion } from './useJumpToQuestion';
import { Icon } from '@/components/ui/Icon';
import type { OperatorWait, Session } from '@redcell/api-client';

function useDismiss(open: boolean, close: () => void, ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open, close, ref]);
}

export function VpnStatus({ session, live }: { session: Session; live: boolean }) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);
  const vpn = useSessionVpn(session, live);
  const close = useCallback(() => setOpen(false), []);
  useDismiss(open, close, wrapRef);

  const { status, name, tunnelIp } = vpn;
  const dot = status === 'connected' ? 'ok' : status === 'failed' ? 'bad' : 'un';
  const summary =
    status === 'connected' && tunnelIp
      ? tunnelIp
      : status === 'disconnected'
        ? `${name} not connected`
        : `${name} ${VPN_WORD[status].toLowerCase()}`;

  return (
    <span className="menu-wrap mobile-hide" ref={wrapRef}>
      <button
        type="button"
        className="chip tab"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`VPN status: ${summary}`}
        onClick={() => setOpen((o) => !o)}
      >
        <span className={`hd ${dot}`} />
        VPN {summary}
        <Icon name="chevronDown" className="caret" />
      </button>
      <div
        className="menu right"
        role="dialog"
        aria-label="VPN status"
        style={{ display: open ? 'block' : 'none', width: 270, padding: '8px 12px' }}
      >
        <VpnDetails sessionId={session.id} live={live} vpn={vpn} />
      </div>
    </span>
  );
}

export function WaitingPill({ wait, onOpen }: { wait: OperatorWait; onOpen: () => void }) {
  const approval = wait.kind === 'approval';
  const asked = wait.askedAt ? `Asked ${timeAgo(wait.askedAt)}. ` : '';
  const tip = approval
    ? `${wait.toolName ? `Approve ${wait.toolName}. ` : ''}${asked}Open the approval in Chat`
    : `${asked}Open the question in Chat`;
  const aria = approval
    ? 'The run is waiting for your approval. Open the approval in Chat'
    : 'The run is waiting for your answer. Open the question in Chat';
  return (
    <button
      type="button"
      className="pill waiting"
      data-tip={tip}
      aria-label={aria}
      onClick={onOpen}
    >
      <span className="d" />
      <span>
        Waiting<span className="mobile-hide">{approval ? ' for approval' : ' for you'}</span>
      </span>
    </button>
  );
}

function RunDetails({ summary, rows, model }: { summary: string; rows: [string, string][]; model?: ReactNode }) {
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
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Run details: ${summary}`}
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
            <Fragment key={k}>
              <div className="flex items-baseline justify-between gap-4">
                <dt className="text-faint">{k}</dt>
                <dd className="m-0 truncate text-right text-text tab">{v}</dd>
              </div>
              {k === 'Model' && model ? <dd className="m-0 -mt-1 text-right">{model}</dd> : null}
            </Fragment>
          ))}
        </dl>
      </div>
    </span>
  );
}

export function ConsoleHeader({
  sessionId,
  onWaitingTitleChange,
}: {
  sessionId: string | null;
  onWaitingTitleChange?: (title: string | null) => void;
}) {
  const nav = useNavigate();
  const { data: session } = useSession(sessionId);
  const { data: runs } = useRuns(sessionId);
  const activeRunId = useUI((s) => s.activeRunId);
  const runId =
    activeRunId && runs?.some((r) => r.id === activeRunId) ? activeRunId : (session?.activeRunId ?? null);
  const { data: run } = useRun(runId);
  const liveRun = liveRunOf(runs);
  const otherLive = liveRun && liveRun.id !== runId && session?.status !== 'planning' ? liveRun : null;
  const { data: liveFresh } = useRun(otherLive?.id ?? null);
  const controlRun = otherLive ? (liveFresh ?? otherLive) : run;
  const controlRunId = controlRun?.id ?? null;
  const planning = session?.status === 'planning';
  const elapsed = useElapsed(run);
  const facts = useModelFacts(run?.provider, run?.model);
  const noCost = !!run && costUnknown(run.costUsd, run.tokens, facts, run.provider);
  const cost = noCost ? 'cost unknown' : fmtCost(run?.costUsd ?? 0);
  const controls = useRunControls();
  const jumpToQuestion = useJumpToQuestion();
  const jumpToApproval = useJumpToApproval();
  const wait = controlRun && !planning ? (controlRun.waitingForOperator ?? null) : null;
  const waitKind = wait?.kind ?? null;
  const waitTitle = wait
    ? waitKind === 'approval'
      ? 'Waiting for approval - REDCELL'
      : 'Waiting for you - REDCELL'
    : null;
  useEffect(() => {
    if (onWaitingTitleChange) {
      onWaitingTitleChange(waitTitle);
      return () => {
        onWaitingTitleChange(null);
      };
    }
    if (!waitTitle) return;
    const prev = document.title;
    document.title = waitTitle;
    return () => {
      document.title = prev;
    };
  }, [waitTitle, onWaitingTitleChange]);
  const { data: coverage } = useCoverageStats(sessionId);
  const tiles = useWorkspace((s) => s.tiles);
  const popped = useWorkspace((s) => s.popped);
  const addPanelAsTile = useWorkspace((s) => s.addPanelAsTile);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const { start: startRun, pending: starting } = useStartRun(sessionId);
  const reset = useWorkspace((s) => s.reset);
  const [newRun, setNewRun] = useState(false);
  const { data: memories } = useEngagementMemories(sessionId ?? undefined);

  const deviceAvailable = session?.kind === 'mobile';
  const kindPanels = panelsFor(session);
  const addable = SWAPPABLE.filter(
    (id) =>
      id !== 'settings' &&
      !usedPanels(tiles).has(id) &&
      !popped[id] &&
      (id !== 'device' || deviceAvailable) &&
      (!kindPanels || kindPanels.includes(id)),
  );

  const shownStatus = run?.status ?? 'queued';
  const status = controlRun?.status ?? 'queued';
  const isRunning = status === 'running';
  const canResume = ['paused', 'failed', 'stopped'].includes(status);
  const canStop = status === 'running' || status === 'paused';
  const stopping = !!controlRunId && controls.stopping.includes(controlRunId);
  const busy = controls.pause.isPending || controls.resume.isPending || stopping;
  const pillCls = shownStatus === 'running' ? '' : shownStatus === 'paused' ? 'paused' : 'stopped';
  const pillTxt = shownStatus === 'running' ? (run ? phaseLabel(run.phase, session?.kind) : 'Live') : runStatusWord(shownStatus);
  const pauseLabel = `${isRunning ? 'Pause' : 'Resume'}${otherLive ? ' live run' : ''}`;
  const stopLabel = `${stopping ? 'Stopping' : 'Stop'}${otherLive ? ' live run' : ''}`;
  const liveTip = otherLive ? `Acts on the live run, ${otherLive.name}, not the run you are viewing` : undefined;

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
      {run && !(wait && !otherLive) && (
        <span className={`pill ${pillCls}`}>
          <span className="d" />
          <span className={wait ? 'phone:sr-only' : 'truncate phone:max-w-[72px]'}>{pillTxt}</span>
        </span>
      )}
      {wait && (
        <WaitingPill
          wait={wait}
          onOpen={() =>
            wait.kind === 'approval'
              ? jumpToApproval(wait.eventId, controlRunId)
              : jumpToQuestion(wait.messageId, controlRunId)
          }
        />
      )}
      <div className="grow" />
      {session?.vpnProfileId ? <VpnStatus session={session} live={status === 'running' || status === 'paused'} /> : null}
      {run && (
        <RunDetails
          summary={planning ? (noCost ? 'Cost unknown' : cost) : `${fmtElapsed(elapsed)}  ${cost}`}
          model={<ModelFactsLine provider={run.provider} model={run.model} />}
          rows={[
            ['Model', run.model],
            ...(planning ? [] : ([['Elapsed', fmtElapsed(elapsed)]] as [string, string][])),
            ['Tokens', fmtTokens(run.tokens)],
            ['Cost', noCost ? 'Unknown' : cost],
            ...(coverage != null && coverage.totalHosts > 0
              ? ([['Coverage', `${coverage.coveragePct}%`]] as [string, string][])
              : []),
            ...(memories && memories.length > 0
              ? ([['Memory', `${memories.length} past engagement${memories.length === 1 ? '' : 's'}`]] as [string, string][])
              : []),
          ]}
        />
      )}
      {controlRun && !planning && (
        <button type="button"
          className="btn"
          data-tip={liveTip}
          aria-label={pauseLabel}
          disabled={busy || (!isRunning && !canResume) || !controlRunId}
          onClick={() =>
            controlRunId && (isRunning ? controls.pause.mutate(controlRunId) : controls.resume.mutate(controlRunId))
          }
        >
          <Icon name={isRunning ? 'pause' : 'play'} className="btn-phone-icon" />
          <span className="mobile-hide">{pauseLabel}</span>
        </button>
      )}
      {controlRun && canStop && (
        <button
          type="button"
          className="btn danger"
          data-tip={liveTip}
          aria-label={stopLabel}
          disabled={busy || !canStop || !controlRunId}
          onClick={() => controlRunId && controls.stop.mutate(controlRunId)}
        >
          <Icon name="stop" className="btn-phone-icon" />
          <span className="mobile-hide">{stopLabel}</span>
        </button>
      )}
      {planning ? (
        <button type="button" className="btn pri" aria-label="Start run" disabled={starting} onClick={() => void startRun()}>
          <Icon name="play" />
          <span className="btn-lbl">Start run</span>
        </button>
      ) : (
        <button type="button" className="btn pri" aria-label="New run" onClick={() => setNewRun(true)}>
          <Icon name="plus" />
          <span className="btn-lbl">New run</span>
        </button>
      )}
      <Dropdown
        align="right"
        width={210}
        label="Report, panels and layout"
        className="mobile-hide"
        options={[
          { value: '__settings', label: 'Session settings' },
          { value: '__report', label: 'Report' },
          ...addable.map((id) => ({ value: id as string, label: `Add ${PANEL_LABELS[id]}` })),
          ...poppedFor(popped, sessionId).map((id) => ({
            value: `__window:${id}`,
            label: `Go to ${PANEL_LABELS[id]} window`,
          })),
          { value: '__reset', label: 'Reset layout' },
        ]}
        onChange={(v) => {
          if (v === '__settings') revealPanel('settings');
          else if (v === '__report') nav(sessionId ? `/reports?session=${sessionId}` : '/reports');
          else if (v === '__reset') reset();
          else if (!v.startsWith('__window:')) addPanelAsTile(v as PanelId);
          else if (sessionId) {
            const run = activeRunId ?? runId;
            openPanelWindow(sessionId, v.slice('__window:'.length) as PanelId, run);
          }
        }}
        trigger={
          <span className="iconbtn" data-tip="Report, panels and layout">
            <Icon name="more" />
          </span>
        }
      />
      <NewRunDialog open={newRun} onClose={() => setNewRun(false)} sessionId={sessionId} />
    </>
  );
}
