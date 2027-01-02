import { Fragment, useMemo, useState } from 'react';
import type { ChatAttachment, Finding, FindingStatus, Severity } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { formatBytes } from '@/lib/format';
import { oneOf, useUrlState } from '@/lib/urlState';
import { useUI } from '@/store/ui';
import { useApi } from '@/lib/api';
import { onActivate } from '@/lib/onActivate';
import { downloadCsv, findingsToCsv } from '@/lib/csv';
import { useFindings, useMergeFindings, useRetestAllFindings, useRetestFinding, useSetFindingStatus, useEvidence, useFindingFiles } from '@/features/hooks';
import { FindingFormDialog } from '@/features/FindingFormDialog';
import { FindingHistory } from '@/features/FindingHistory';
import {
  FINDING_STATUSES,
  findingStatusColor,
  findingStatusLabel,
} from '@/features/findingStatus';
import { Button, Empty, SeverityTag, Spinner } from '@/components/ui/primitives';
import { FilterCount } from '@/components/ui/FilterCount';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Select } from '@/components/ui/Dropdown';
import { Icon } from '@/components/ui/Icon';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { ImageThumb, Lightbox, fromFile, showsInline } from './chat/Attachments';

const SEVERITY_FILTER = ['critical', 'high', 'medium', 'low', 'info'];
const SORT_OPTIONS = ['newest', 'severity'] as const;
const SEV_RANK: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };

function locPath(loc: string): string {
  try { const u = new URL(loc.split(/\s/)[0]!); return (u.host + u.pathname).toLowerCase(); } catch { return loc.toLowerCase().split(/\s/)[0]!; }
}

function titleSimilar(a: string, b: string): boolean {
  const na = a.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const nb = b.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  if (na && na === nb) return true;
  const wa = new Set(na.split(' ').filter((w) => w.length > 2));
  const wb = new Set(nb.split(' ').filter((w) => w.length > 2));
  const shared = [...wa].filter((w) => wb.has(w)).length;
  return shared >= 2 && shared / Math.min(wa.size, wb.size) >= 0.5;
}

function duplicateGroups(findings: Finding[]) {
  const active = findings.filter((f) => f.status !== 'dismissed');
  const parent = new Map<string, string>(active.map((f) => [f.id, f.id]));
  const find = (x: string): string => {
    let r = x;
    while (parent.get(r) !== r) r = parent.get(r)!;
    while (parent.get(x) !== r) {
      const next = parent.get(x)!;
      parent.set(x, r);
      x = next;
    }
    return r;
  };
  const union = (a: string, b: string) => parent.set(find(a), find(b));
  for (let i = 0; i < active.length; i++) {
    for (let j = i + 1; j < active.length; j++) {
      const a = active[i]!;
      const b = active[j]!;
      const sameLoc = !!a.location && !!b.location && locPath(a.location) === locPath(b.location);
      if (!sameLoc) continue;
      const similar = titleSimilar(a.title, b.title);
      const sameCwe = !!a.cwe && a.cwe === b.cwe;
      if (similar || sameCwe) union(a.id, b.id);
    }
  }
  const byRoot = new Map<string, Finding[]>();
  for (const f of active) {
    const r = find(f.id);
    (byRoot.get(r) ?? byRoot.set(r, []).get(r)!).push(f);
  }
  const dupsOf = new Map<string, string[]>();
  const isDup = new Set<string>();
  for (const group of byRoot.values()) {
    if (group.length < 2) continue;
    const [canonical, ...rest] = group;
    dupsOf.set(canonical!.id, rest.map((r) => r.id));
    rest.forEach((r) => isDup.add(r.id));
  }
  return { dupsOf, isDup };
}

function FindingFilesSection({ sessionId, findingId }: { sessionId: string; findingId: string }) {
  const api = useApi();
  const query = useFindingFiles(sessionId, findingId);
  const { data, isLoading } = query;
  const [viewing, setViewing] = useState<ChatAttachment | null>(null);

  if (loadFailed(query)) return <LoadError what="the files" onRetry={query.refetch} />;
  if (isLoading) return null;
  if (!data || data.length === 0) return null;
  const images = data.map(fromFile).filter(showsInline);
  const others = data.filter((f) => !images.some((i) => i.fileId === f.id));

  return (
    <div className="mb-3">
      <div className="mb-2 font-mono text-[9.5px] font-bold uppercase tracking-wider text-accent">
        Files ({data.length})
      </div>
      {images.length ? (
        <div className="mb-2 flex flex-wrap gap-2">
          {images.map((att) => (
            <ImageThumb key={att.fileId} att={att} onOpen={setViewing} />
          ))}
        </div>
      ) : null}
      <Lightbox att={viewing} onClose={() => setViewing(null)} />
      {others.map((f) => (
        <a
          key={f.id}
          href={api.files.downloadUrl(f.id)}
          className="flex items-center gap-2 rounded px-2 py-1 text-xs hover:bg-elev phone:min-h-[var(--rc-tap-min)]"
          data-tip={f.filename}
        >
          <span className="min-w-0 flex-1 truncate font-mono text-text">{f.filename}</span>
          <span className="flex-none font-mono text-[10px] uppercase text-faint">{f.source}</span>
          <span className="flex-none font-mono text-[10px] text-faint">{formatBytes(f.size)}</span>
        </a>
      ))}
    </div>
  );
}

function EvidenceSection({ sessionId, findingId }: { sessionId: string; findingId: string }) {
  const query = useEvidence(sessionId, findingId);
  const { data, isLoading } = query;
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (loadFailed(query)) return <LoadError what="the evidence" onRetry={query.refetch} />;
  if (isLoading) return <div className="py-2 text-xs text-faint">Loading evidence...</div>;
  if (!data || data.length === 0) return <div className="py-2 text-xs text-faint">No bound evidence.</div>;

  return (
    <div>
      <div className="mb-2 font-mono text-[9.5px] font-bold uppercase tracking-wider text-accent">
        Evidence ({data.length})
      </div>
      {data.map((e) => (
        <div key={e.id} className="mb-1">
          <button
            type="button"
            onClick={() => setExpandedId(expandedId === e.id ? null : e.id)}
            className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-xs hover:bg-elev phone:min-h-[var(--rc-tap-min)]"
          >
            <span className="flex-none font-mono text-muted">{e.method}</span>
            <span className="min-w-0 flex-1 truncate font-mono text-faint">{e.url}</span>
            <span className="flex-none font-mono text-faint">{e.status || ''}</span>
          </button>
          {expandedId === e.id && (
            <div className="ml-2 mt-1 grid grid-cols-2 gap-3 rounded border border-border bg-bg p-2 phone:ml-0 phone:grid-cols-1">
              {e.requestHeaders && (
                <div className="min-w-0">
                  <div className="mb-1 font-mono text-[9px] font-bold uppercase text-faint">Req Headers</div>
                  <pre className="max-h-32 overflow-auto font-mono text-[10px] text-muted whitespace-pre-wrap break-all">{e.requestHeaders}</pre>
                </div>
              )}
              {e.requestBody && (
                <div className="min-w-0">
                  <div className="mb-1 font-mono text-[9px] font-bold uppercase text-faint">Req Body</div>
                  <pre className="max-h-32 overflow-auto font-mono text-[10px] text-muted whitespace-pre-wrap break-all">{e.requestBody}</pre>
                </div>
              )}
              {e.responseHeaders && (
                <div className="min-w-0">
                  <div className="mb-1 font-mono text-[9px] font-bold uppercase text-faint">Resp Headers</div>
                  <pre className="max-h-32 overflow-auto font-mono text-[10px] text-muted whitespace-pre-wrap break-all">{e.responseHeaders}</pre>
                </div>
              )}
              {e.responseBody && (
                <div className="min-w-0">
                  <div className="mb-1 font-mono text-[9px] font-bold uppercase text-faint">Resp Body</div>
                  <pre className="max-h-32 overflow-auto font-mono text-[10px] text-muted whitespace-pre-wrap break-all">{e.responseBody}</pre>
                </div>
              )}
              {!e.requestHeaders && !e.requestBody && !e.responseHeaders && !e.responseBody && (
                <div className="col-span-2 text-xs text-faint phone:col-span-1">No detailed traffic data.</div>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export function FindingsPanel() {
  const engId = useUI((s) => s.activeSessionId);
  const selection = useUI((s) => s.selection);
  const select = useUI((s) => s.select);
  const query = useFindings(engId);
  const { data, isLoading } = query;
  const setStatus = useSetFindingStatus();
  const merge = useMergeFindings();
  const [confirm, confirmDialog] = useConfirm();
  const retest = useRetestFinding();
  const retestAll = useRetestAllFindings();
  const busy = setStatus.isPending || merge.isPending || retest.isPending || retestAll.isPending;

  const [q, setQ] = useUrlState('findingQuery', { default: '', debounce: 250 });
  const [sev, setSev] = useUrlState('findingSeverity', { default: '', parse: oneOf(SEVERITY_FILTER), history: 'replace' });
  const [statusFilter, setStatusFilter] = useUrlState<string>('findingStatus', { default: '', parse: oneOf(FINDING_STATUSES), history: 'replace' });
  const [sort, setSort] = useUrlState<string>('findingSort', { default: 'newest', parse: oneOf(SORT_OPTIONS), history: 'replace' });
  const [dialog, setDialog] = useState<{ mode: 'create' } | { mode: 'edit'; finding: Finding } | null>(null);

  const { dupsOf, isDup } = useMemo(() => duplicateGroups(data ?? []), [data]);
  const filtered = useMemo(() => {
    const base = (data ?? []).filter(
      (f) =>
        (!sev || f.severity === sev) &&
        (!statusFilter || f.status === statusFilter) &&
        (!q || `${f.title} ${f.location} ${f.id}`.toLowerCase().includes(q.toLowerCase())),
    );
    if (sort !== 'severity') {
      return [...base].sort((a, b) => (Date.parse(b.createdAt) || 0) - (Date.parse(a.createdAt) || 0));
    }
    return [...base].sort((a, b) => SEV_RANK[a.severity] - SEV_RANK[b.severity] || b.cvss - a.cvss);
  }, [data, sev, statusFilter, q, sort]);

  if (loadFailed(query)) return <LoadError what="the findings" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  const rows = data ?? [];
  const isFiltered = Boolean(q || sev || statusFilter);

  const th = 'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

  const move = (e: React.MouseEvent, id: string, status: FindingStatus) => {
    e.stopPropagation();
    setStatus.mutate({ id, status });
  };

  const askMerge = (kept: Finding, duplicates: Finding[]) =>
    confirm({
      title: 'Merge findings',
      body: (
        <>
          <p className="m-0">{`Keep ${kept.id} "${kept.title}" at ${kept.location} and dismiss these as duplicates of it?`}</p>
          <ul className="mb-0 mt-2 max-h-60 list-none overflow-auto p-0">
            {duplicates.map((d) => (
              <li key={d.id} className="border-t border-border py-1.5">
                <span className="text-text">{`${d.id} "${d.title}"`}</span>
                <span className="block font-mono text-[11px]">{d.location}</span>
              </li>
            ))}
          </ul>
        </>
      ),
      action: `Merge ${duplicates.length}`,
      run: () => merge.mutate({ primaryId: kept.id, duplicateIds: duplicates.map((d) => d.id) }),
    });

  return (
    <div className="flex h-full flex-col">
      {confirmDialog}
      <div className="flex flex-none flex-wrap items-center gap-2 border-b border-border bg-bg2 px-3 py-1.5">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          data-unsaved={false}
          placeholder="Filter findings..."
          className="h-7 min-w-[140px] flex-1 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-text outline-none placeholder:text-faint focus:border-accent phone:basis-full"
        />
        <div className="w-28 flex-none phone:w-auto phone:min-w-0 phone:flex-1">
          <Select
            value={sev}
            onChange={setSev}
            placeholder="Severity"
            className="!h-7 !py-0 !text-[11px]"
            options={[
              { value: '', label: 'All severities' },
              ...SEVERITY_FILTER.map((s) => ({ value: s, label: s })),
            ]}
          />
        </div>
        <div className="w-32 flex-none phone:w-auto phone:min-w-0 phone:flex-1">
          <Select
            value={statusFilter}
            onChange={setStatusFilter}
            placeholder="Status"
            className="!h-7 !py-0 !text-[11px]"
            options={[
              { value: '', label: 'All statuses' },
              ...FINDING_STATUSES.map((s) => ({ value: s, label: findingStatusLabel(s) })),
            ]}
          />
        </div>
        <div className="w-36 flex-none phone:w-auto phone:min-w-0 phone:flex-1">
          <Select
            value={sort}
            onChange={setSort}
            placeholder="Sort"
            className="!h-7 !py-0 !text-[11px] phone:!h-auto phone:min-h-[var(--rc-tap-min)]"
            options={[
              { value: 'newest', label: 'Newest first' },
              { value: 'severity', label: 'Most severe first' },
            ]}
          />
        </div>
        <FilterCount shown={filtered.length} total={rows.length} filtered={isFiltered} noun="findings" />
        <Button
          variant="primary"
          className="h-7 flex-none whitespace-nowrap px-2.5 text-[11px]"
          disabled={!engId}
          onClick={() => setDialog({ mode: 'create' })}
        >
          New Finding
        </Button>
        {engId && (
          <Button
            variant="subtle"
            className="h-7 flex-none whitespace-nowrap px-2 text-[11px]"
            disabled={busy || rows.length === 0}
            onClick={() => retestAll.mutate(engId)}
          >
            Retest All
          </Button>
        )}
        <Button
          variant="subtle"
          className="h-7 flex-none whitespace-nowrap px-2 text-[11px] phone:min-h-[var(--rc-tap-min)]"
          disabled={!engId || filtered.length === 0}
          onClick={() => {
            if (engId) downloadCsv(`findings-${engId}.csv`, findingsToCsv(filtered));
          }}
        >
          Export CSV
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
      {rows.length === 0 ? (
        <Empty>No findings yet. Create a finding to get started.</Empty>
      ) : (
      <>
      <table className="w-full border-collapse text-xs tbl-cards panel-cards">
        <thead>
          <tr>
            <th className={th}>ID</th>
            <th className={th}>Sev</th>
            <th className={th}>Title</th>
            <th className={th}>Location</th>
            <th className={th}>Status</th>
            <th className={th}>Retest</th>
            <th className={th} />
          </tr>
        </thead>
        <tbody>
          {filtered.map((f) => {
            const active = selection?.type === 'finding' && selection.id === f.id;
            const dupIds = dupsOf.get(f.id);
            const dismissed = f.status === 'dismissed';
            const toggle = () => select(active ? null : { type: 'finding', id: f.id });
            return (
              <Fragment key={f.id}>
                <tr
                  tabIndex={0}
                  aria-expanded={active}
                  onClick={toggle}
                  onKeyDown={onActivate(toggle)}
                  className={cn(
                    'cursor-pointer border-b border-border hover:bg-panel2',
                    active && 'bg-panel2',
                    dismissed && 'opacity-50',
                  )}
                >
                <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="ID">{f.id}</td>
                <td className="px-3 py-2" data-label="Severity"><SeverityTag sev={f.severity} cvss={f.cvss} /></td>
                <td className={cn('px-3 py-2 text-text panel-card-stack', dismissed && 'line-through')} data-label="Title">{f.title}</td>
                <td className="px-3 py-2 font-mono text-faint panel-card-stack" data-label="Location">{f.location}</td>
                <td className="px-3 py-2 whitespace-nowrap" data-label="Status">
                  <span className="phone:inline-flex phone:flex-wrap phone:items-center phone:justify-end phone:gap-2">
                    <span
                      className={cn(
                        'font-mono text-[11px]',
                        (f.status === 'verified' || f.status === 'fixed' || f.status === 'accepted_risk') && 'font-bold',
                      )}
                      style={{ color: findingStatusColor(f.status) }}
                    >
                      {findingStatusLabel(f.status)}
                    </span>
                    {isDup.has(f.id) && (
                      <span className="ml-2 rounded border border-border px-1 font-mono text-[9px] uppercase tracking-wider text-faint phone:ml-0">
                        dup
                      </span>
                    )}
                    {f.evidenceRequest && (
                      <span className="ml-2 rounded border border-accent/30 bg-accent-dim px-1 font-mono text-[9px] uppercase tracking-wider text-accent-ink phone:ml-0">
                        evidence
                      </span>
                    )}
                  </span>
                </td>
                <td className="px-3 py-2 whitespace-nowrap" data-label="Retest">
                  {f.retestStatus === 'reproducible' && (
                    <span className="rounded bg-red-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-red-400">
                      Reproducible
                    </span>
                  )}
                  {f.retestStatus === 'fixed' && (
                    <span className="rounded bg-blue-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-blue-400">
                      Fixed
                    </span>
                  )}
                  {f.retestStatus === 'inconclusive' && (
                    <span className="rounded bg-yellow-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-yellow-400">
                      Inconclusive
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 text-right whitespace-nowrap panel-card-actions">
                  <div className="flex flex-wrap justify-end gap-1">
                    <Button
                      variant="subtle"
                      className="h-6 px-2 text-[11px]"
                      onClick={(e) => {
                        e.stopPropagation();
                        setDialog({ mode: 'edit', finding: f });
                      }}
                    >
                      Edit
                    </Button>
                    {!dismissed && engId && (
                      <Button
                        variant="subtle"
                        className="h-6 px-2 text-[11px]"
                        disabled={busy}
                        onClick={(e) => {
                          e.stopPropagation();
                          retest.mutate({ sessionId: engId, findingId: f.id });
                        }}
                      >
                        Retest
                      </Button>
                    )}
                    {dupIds && dupIds.length > 0 && (
                      <Button
                        variant="subtle"
                        className="h-6 px-2 text-[11px]"
                        disabled={busy}
                        onClick={(e) => {
                          e.stopPropagation();
                          askMerge(f, rows.filter((d) => dupIds.includes(d.id)));
                        }}
                        data-tip="Dismiss the likely duplicates of this finding"
                      >
                        Merge {dupIds.length}
                      </Button>
                    )}
                    {f.status !== 'verified' && !dismissed && (
                      <Button variant="subtle" className="h-6 px-2 text-[11px]" disabled={busy}
                        onClick={(e) => move(e, f.id, 'verified')}>
                        Verify
                      </Button>
                    )}
                    {f.status !== 'fixed' && !dismissed && (
                      <Button variant="subtle" className="h-6 px-2 text-[11px]" disabled={busy}
                        onClick={(e) => move(e, f.id, 'fixed')}>
                        Fixed
                      </Button>
                    )}
                    {f.status !== 'accepted_risk' && !dismissed && (
                      <Button variant="subtle" className="h-6 px-2 text-[11px]" disabled={busy}
                        onClick={(e) => move(e, f.id, 'accepted_risk')}>
                        Accept Risk
                      </Button>
                    )}
                    {!dismissed ? (
                      <Button variant="subtle" className="h-6 px-2 text-[11px]" disabled={busy}
                        onClick={(e) => move(e, f.id, 'dismissed')}>
                        Dismiss
                      </Button>
                    ) : (
                      <Button variant="subtle" className="h-6 px-2 text-[11px]" disabled={busy}
                        onClick={(e) => move(e, f.id, 'candidate')}>
                        Reopen
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
              {active && engId && (
                <tr className="panel-card-detail">
                  <td colSpan={7} className="border-b border-border bg-panel2 p-0">
                    <div className="max-w-full overflow-hidden px-4 py-3 phone:px-3">
                      <div className="mb-2 flex items-center justify-between">
                        <span className="font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint">
                          {f.id}
                        </span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            select(null);
                          }}
                          className="rounded px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-faint hover:bg-elev hover:text-text phone:min-h-[var(--rc-tap-min)]"
                        >
                          Collapse <Icon name="close" size={11} className="ml-1 inline" />
                        </button>
                      </div>
                      {f.description && (
                        <div className="mb-3">
                          <div className="mb-1 font-mono text-[9.5px] font-bold uppercase tracking-wider text-accent">
                            Description
                          </div>
                          <p className="m-0 whitespace-pre-wrap text-xs text-muted">{f.description}</p>
                        </div>
                      )}
                      {f.remediation && (
                        <div className="mb-3">
                          <div className="mb-1 font-mono text-[9.5px] font-bold uppercase tracking-wider text-accent">
                            Remediation
                          </div>
                          <p className="m-0 whitespace-pre-wrap text-xs text-muted">{f.remediation}</p>
                        </div>
                      )}
                      <FindingFilesSection sessionId={engId} findingId={f.id} />
                      <EvidenceSection sessionId={engId} findingId={f.id} />
                      <FindingHistory findingId={f.id} />
                    </div>
                  </td>
                </tr>
              )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
      {filtered.length === 0 ? <Empty>No findings match the filter.</Empty> : null}
      </>
      )}
      </div>
      <FindingFormDialog
        open={dialog !== null}
        onClose={() => setDialog(null)}
        sessionId={engId}
        finding={dialog?.mode === 'edit' ? dialog.finding : null}
        onSaved={(saved) => {
          if (dialog?.mode === 'create') {
            if (sev && sev !== saved.severity) setSev('');
            if (statusFilter && statusFilter !== saved.status) setStatusFilter('');
            if (q && !`${saved.title} ${saved.location} ${saved.id}`.toLowerCase().includes(q.toLowerCase())) {
              setQ('');
            }
            select({ type: 'finding', id: saved.id });
          }
        }}
      />
    </div>
  );
}
