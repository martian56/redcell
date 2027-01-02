import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { Finding, FindingStatus, Severity } from '@redcell/api-client';
import { useFindings, useSessions, useSetFindingStatus } from '@/features/hooks';
import { FindingFormDialog } from '@/features/FindingFormDialog';
import { FindingHistory } from '@/features/FindingHistory';
import {
  FINDING_STATUSES,
  findingStatusColor,
  findingStatusLabel,
} from '@/features/findingStatus';
import { CopyButton } from '@/components/ui/CopyButton';
import { Select } from '@/components/ui/Dropdown';
import { SEVERITIES, SEVERITY_LABEL, sevVar } from '@/lib/format';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { toast } from '@/components/ui/toast';
import { oneOf, useUrlState } from '@/lib/urlState';
import { useIsMobile } from '@/lib/useIsMobile';
import { Link } from 'react-router-dom';
import { runPath } from '../useConsoleRun';
import { FilterMenu, onActivate } from './shared';

const sevRank: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
const shortId = (id: string) => id.replace(/^find-|^f-/, '').slice(0, 6);
const CWE_ID_PATTERN = /\bCWE-0*([1-9]\d*)\b/i;
const cweUrl = (value: string): string | null => {
  const match = CWE_ID_PATTERN.exec(value);
  return match ? `https://cwe.mitre.org/data/definitions/${match[1]}.html` : null;
};
const SEV_FILTER = ['all', ...SEVERITIES] as const;
const STATUS_FILTER = ['all', ...FINDING_STATUSES] as const;

export function FindingsPage() {
  const sessionsQuery = useSessions();
  const { data: sessions } = sessionsQuery;
  const list = useMemo(() => sessions ?? [], [sessions]);

  const [sessionParam, setSessionId] = useUrlState<string>('session', { default: '', history: 'replace' });
  const [sev, setSev] = useUrlState<string>('severity', { default: 'all', parse: oneOf(SEV_FILTER), history: 'replace' });
  const [status, setStatus] = useUrlState<string>('status', { default: 'all', parse: oneOf(STATUS_FILTER), history: 'replace' });
  const [selParam, setSelId] = useUrlState<string>('finding', { default: '' });

  const sessionId = useMemo(() => {
    if (list.some((s) => s.id === sessionParam)) return sessionParam;
    return [...list].sort((a, b) => b.findingsCount - a.findingsCount)[0]?.id ?? '';
  }, [list, sessionParam]);

  const findingsQuery = useFindings(sessionId || null);
  const { data: findings, isLoading: findingsLoading } = findingsQuery;
  const setStatusM = useSetFindingStatus();
  const detailRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const isMobile = useIsMobile();
  const [dialog, setDialog] = useState<{ mode: 'create' } | { mode: 'edit'; finding: Finding } | null>(null);

  const filtered = useMemo(() => {
    return (findings ?? [])
      .filter((f) => (sev === 'all' || f.severity === sev) && (status === 'all' || f.status === status))
      .sort((a, b) => sevRank[a.severity] - sevRank[b.severity] || b.cvss - a.cvss);
  }, [findings, sev, status]);

  const selId = filtered.some((f) => f.id === selParam) ? selParam : (filtered[0]?.id ?? null);

  const sel = filtered.find((f) => f.id === selId) ?? null;
  const references = (sel?.references ?? []).map((r) => r.trim()).filter(Boolean);
  const cweHref = sel?.cwe ? cweUrl(sel.cwe) : null;

  const counts: Record<string, number> = {};
  filtered.forEach((f) => (counts[f.severity] = (counts[f.severity] ?? 0) + 1));

  const showDetails = () => requestAnimationFrame(() => detailRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }));

  const pick = (id: string) => {
    setSelId(id);
    if (isMobile) showDetails();
  };

  const onFindingKey = (e: KeyboardEvent<HTMLDivElement>, id: string) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const rows = Array.from(listRef.current?.querySelectorAll<HTMLElement>('.fitem[data-id]') ?? []);
      const at = rows.indexOf(e.currentTarget);
      const next = rows[at + (e.key === 'ArrowDown' ? 1 : -1)];
      if (next?.dataset.id) {
        next.focus();
        setSelId(next.dataset.id, 'replace');
      }
      return;
    }
    onActivate(() => pick(id))(e);
  };

  // The finding a link opened the page on. Its details are brought into view once it has loaded.
  const linkedId = useRef(selParam);
  useEffect(() => {
    if (!selId || !linkedId.current) return;
    if (isMobile && selId === linkedId.current) showDetails();
    linkedId.current = '';
  }, [selId, isMobile]);

  const act = async (f: Finding, next: FindingStatus) => {
    if (f.status === next) return;
    try {
      await setStatusM.mutateAsync({ id: f.id, status: next });
      toast(
        next === 'verified'
          ? 'Finding verified'
          : next === 'dismissed'
            ? 'Finding dismissed'
            : `Finding marked as ${findingStatusLabel(next)}`,
        next === 'dismissed' ? 'warning' : 'success',
      );
    } catch {
      return;
    }
  };

  let lastSev: string | null = null;

  const isFindingsLoading = findingsLoading || sessions === undefined || (!sessionId && list.length > 0);
  const hasFilters = sev !== 'all' || status !== 'all';
  const clearFilters = () => {
    setSev('all');
    setStatus('all');
  };

  if (loadFailed(sessionsQuery)) {
    return (
      <div className="wrap">
        <LoadError what="the sessions" onRetry={sessionsQuery.refetch} />
      </div>
    );
  }

  return (
    <div className="wrap">
      <div className="filters">
        <FilterMenu
          prefix="Session: "
          value={sessionId}
          onChange={(v) => {
            setSessionId(v);
            setSelId('', 'replace');
          }}
          icon
          options={list.map((s) => ({ value: s.id, label: s.name }))}
        />
        <FilterMenu
          prefix="Severity: "
          value={sev}
          onChange={setSev}
          options={[{ value: 'all', label: 'All' }, ...SEVERITIES.map((s) => ({ value: s, label: SEVERITY_LABEL[s] }))]}
        />
        <FilterMenu
          prefix="Status: "
          value={status}
          onChange={setStatus}
          options={[
            { value: 'all', label: 'All' },
            ...FINDING_STATUSES.map((s) => ({ value: s, label: findingStatusLabel(s) })),
          ]}
        />
        <button
          type="button"
          className="btn pri sm"
          style={{ marginLeft: 'auto' }}
          disabled={!sessionId}
          onClick={() => setDialog({ mode: 'create' })}
        >
          New Finding
        </button>
      </div>
      <div className="tri">
        <div className="card">
          <div style={{ padding: 0 }} ref={listRef}>
            {loadFailed(findingsQuery) ? (
              <LoadError what="the findings" onRetry={findingsQuery.refetch} />
            ) : filtered.length === 0 ? (
              <div className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                {isFindingsLoading ? (
                  'Loading...'
                ) : (
                  <>
                    <div>No findings match.</div>
                    {hasFilters ? (
                      <div style={{ marginTop: 10 }}>
                        <button
                          type="button"
                          className="btn sm phone:min-h-[var(--rc-tap-min)]"
                          onClick={clearFilters}
                        >
                          Clear filters
                        </button>
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            ) : (
              filtered.map((f) => {
                const head =
                  f.severity !== lastSev ? (
                    <div className="grp" key={`g-${f.severity}`}>
                      <span className="gs" style={{ background: sevVar(f.severity) }} />
                      {SEVERITY_LABEL[f.severity]} <span className="gc">{counts[f.severity]}</span>
                    </div>
                  ) : null;
                lastSev = f.severity;
                return (
                  <div key={f.id}>
                    {head}
                    <div
                      className={`fitem${f.id === selId ? ' sel' : ''}${f.status === 'dismissed' ? ' dismissed' : ''}`}
                      data-id={f.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => pick(f.id)}
                      onKeyDown={(e) => onFindingKey(e, f.id)}
                    >
                      <span className={`sev ${f.severity}`} />
                      <span className="fid mono">{shortId(f.id)}</span>
                      <span className="ftt">{f.title}</span>
                      <span className="floc mono">{f.location.split('· ').pop()}</span>
                      <span className="fcv tab">{f.cvss.toFixed(1)}</span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
        <div className="detail" ref={detailRef}>
          <div className="card">
            <div className="card-b">
              {!sel ? (
                <div className="meta" style={{ padding: 10 }}>
                  Select a finding.
                </div>
              ) : (
                <>
                  <span className="tagpill" style={{ background: sevVar(sel.severity) }}>
                    {sel.severity.toUpperCase()} · {sel.cvss.toFixed(1)}
                  </span>
                  <div className="dh" style={{ marginTop: 10 }}>
                    {sel.title}
                  </div>
                  <div className="kv">
                    <span className="k">Finding</span>
                    <span className="v mono">{shortId(sel.id)}</span>
                  </div>
                  {sel.runId && (
                    <div className="kv phone:items-center phone:py-0!">
                      <span className="k">Run</span>
                      <Link
                        className="v underline underline-offset-2 phone:inline-flex phone:min-h-[var(--rc-tap-min)] phone:items-center"
                        to={runPath(sel.sessionId, sel.runId)}
                      >
                        Open run
                      </Link>
                    </div>
                  )}
                  <div className="kv">
                    <span className="k">Location</span>
                    <span className="v flex items-center gap-1.5">
                      <span className="mono min-w-0">{sel.location}</span>
                      <CopyButton key={`${sel.id} ${sel.location}`} text={sel.location} label="Copy location" />
                    </span>
                  </div>
                  {sel.cwe && (
                    <div className={cweHref ? 'kv phone:items-center phone:py-0!' : 'kv'}>
                      <span className="k">CWE</span>
                      <span className="v">
                        {cweHref ? (
                          <a
                            className="text-accent-ink underline hover:opacity-80 phone:inline-flex phone:min-h-[var(--rc-tap-min)] phone:items-center phone:justify-end"
                            href={cweHref}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {sel.cwe}
                          </a>
                        ) : (
                          sel.cwe
                        )}
                      </span>
                    </div>
                  )}
                  {sel.cvssVector && (
                    <div className="kv">
                      <span className="k">CVSS vector</span>
                      <span className="v mono">{sel.cvssVector}</span>
                    </div>
                  )}
                  <div className="kv">
                    <span className="k">Status</span>
                    <span
                      className="v"
                      style={{
                        color: findingStatusColor(sel.status),
                      }}
                    >
                      {findingStatusLabel(sel.status)}
                    </span>
                  </div>
                  {sel.description && (
                    <div style={{ margin: '12px 0 4px' }}>
                      <div className="meta" style={{ textTransform: 'uppercase', fontSize: '10px', marginBottom: 4 }}>
                        Description
                      </div>
                      <p style={{ fontSize: '12.5px', color: 'var(--tx-2)', lineHeight: 1.55, margin: 0, whiteSpace: 'pre-wrap' }}>
                        {sel.description}
                      </p>
                    </div>
                  )}
                  {sel.remediation && (
                    <div style={{ margin: '12px 0 4px' }}>
                      <div className="meta" style={{ textTransform: 'uppercase', fontSize: '10px', marginBottom: 4 }}>
                        Remediation
                      </div>
                      <p style={{ fontSize: '12.5px', color: 'var(--tx-2)', lineHeight: 1.55, margin: 0, whiteSpace: 'pre-wrap' }}>
                        {sel.remediation}
                      </p>
                    </div>
                  )}
                  {references.length > 0 && (
                    <div style={{ margin: '12px 0 4px' }}>
                      <div className="meta" style={{ textTransform: 'uppercase', fontSize: '10px', marginBottom: 4 }}>
                        References
                      </div>
                      <ul
                        aria-label="References"
                        className="[overflow-wrap:anywhere]"
                        style={{ fontSize: '12.5px', color: 'var(--tx-2)', lineHeight: 1.55, margin: 0, padding: 0, listStyle: 'none' }}
                      >
                        {references.map((reference, i) => (
                          <li key={i}>
                            {/^https?:\/\//i.test(reference) ? (
                              <a
                                className="underline hover:text-text phone:flex phone:min-h-[var(--rc-tap-min)] phone:items-center"
                                href={reference}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                {reference}
                              </a>
                            ) : (
                              reference
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  <div className="flex flex-wrap items-center gap-2" style={{ marginTop: 14 }}>
                    <button
                      type="button"
                      className="btn sm"
                      onClick={() => setDialog({ mode: 'edit', finding: sel })}
                    >
                      Edit
                    </button>
                    <button type="button"
                      className="btn pri sm"
                      disabled={setStatusM.isPending || sel.status === 'verified'}
                      onClick={() => void act(sel, 'verified')}
                    >
                      {sel.status === 'verified' ? 'Verified' : 'Verify'}
                    </button>
                    <button type="button"
                      className="btn sm"
                      disabled={setStatusM.isPending}
                      onClick={() => void act(sel, sel.status === 'dismissed' ? 'candidate' : 'dismissed')}
                    >
                      {sel.status === 'dismissed' ? 'Restore' : 'Dismiss'}
                    </button>
                  </div>
                  <div className="mt-2.5 flex items-center gap-2" role="group" aria-label="Change status">
                    <span className="meta" style={{ fontSize: '11px' }}>Set status</span>
                    <div className="min-w-0 flex-1">
                      <Select
                        value={sel.status}
                        onChange={(next) => void act(sel, next)}
                        disabled={setStatusM.isPending}
                        className="!h-8 !py-0 !text-[12px]"
                        options={FINDING_STATUSES.map((s) => ({
                          value: s,
                          label: findingStatusLabel(s),
                        }))}
                      />
                    </div>
                  </div>
                  <FindingHistory findingId={sel.id} />
                </>
              )}
            </div>
          </div>
        </div>
      </div>
      <FindingFormDialog
        open={dialog !== null}
        onClose={() => setDialog(null)}
        sessionId={sessionId || null}
        finding={dialog?.mode === 'edit' ? dialog.finding : null}
        onSaved={(saved) => {
          if (dialog?.mode === 'create') {
            if (sev !== 'all' && sev !== saved.severity) setSev('all', 'replace');
            if (status !== 'all' && status !== saved.status) setStatus('all', 'replace');
            setSelId(saved.id);
          }
        }}
      />
    </div>
  );
}
