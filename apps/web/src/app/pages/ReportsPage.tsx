import { useEffect, useMemo, useRef } from 'react';
import { Link } from 'react-router-dom';
import type { ReportFormat, Severity } from '@redcell/api-client';
import { useCreateReport, useDeleteReport, useFindings, useReports, useSessions } from '@/features/hooks';
import { fileDownloadUrl } from '@/lib/api';
import { sevVar, timeAgo } from '@/lib/format';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { toast } from '@/components/ui/toast';
import { useUrlState } from '@/lib/urlState';
import { FilterMenu } from './shared';
import { Icon } from '@/components/ui/Icon';

const ALL_FORMATS: ReportFormat[] = ['pdf', 'json', 'sarif'];
const sevRank: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };

export function ReportsPage() {
  const sessionsQuery = useSessions();
  const { data: sessions } = sessionsQuery;
  const list = useMemo(() => sessions ?? [], [sessions]);
  const [sessionParam, setSessionId] = useUrlState<string>('session', { default: '', history: 'replace' });

  const sessionId = useMemo(() => {
    if (list.some((s) => s.id === sessionParam)) return sessionParam;
    return [...list].sort((a, b) => b.findingsCount - a.findingsCount)[0]?.id ?? '';
  }, [list, sessionParam]);

  const [reportParam, setReportParam] = useUrlState<string>('report', { default: '' });
  const reportNow = useRef(reportParam);
  reportNow.current = reportParam;
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const reportsQuery = useReports(sessionId || null);
  const { data: reports, isFetching, refetch } = reportsQuery;
  const lookedFor = useRef('');
  useEffect(() => {
    if (!reportParam || !reports || isFetching || reports.some((r) => r.id === reportParam)) return;
    const key = `${sessionId}/${reportParam}`;
    if (lookedFor.current === key) return;
    lookedFor.current = key;
    void refetch();
  }, [reportParam, reports, isFetching, refetch, sessionId]);

  const findingsQuery = useFindings(sessionId || null);
  const { data: findings } = findingsQuery;
  const create = useCreateReport(sessionId || null);
  const remove = useDeleteReport();
  const [confirm, confirmDialog] = useConfirm();
  const session = list.find((s) => s.id === sessionId);

  const recorded = useMemo(() => findings?.filter((f) => f.status !== 'dismissed'), [findings]);
  const severe = recorded?.filter((f) => f.severity === 'critical' || f.severity === 'high').length ?? 0;

  const top = useMemo(
    () => [...(recorded ?? [])].sort((a, b) => sevRank[a.severity] - sevRank[b.severity] || b.cvss - a.cvss).slice(0, 6),
    [recorded],
  );

  const generate = async () => {
    if (!sessionId) return;
    try {
      await create.mutateAsync({ title: `Assessment of ${session?.name ?? 'the session'}`, formats: ALL_FORMATS });
      toast('Report queued', 'success');
    } catch {
      return;
    }
  };

  const deleteReport = async (id: string) => {
    // Avoid a second refetch if the invalidated list comes back before the URL param clears.
    const key = `${sessionId}/${id}`;
    const prevLookedFor = lookedFor.current;
    if (id === reportNow.current) lookedFor.current = key;
    try {
      await remove.mutateAsync(id);
    } catch {
      if (lookedFor.current === key) lookedFor.current = prevLookedFor;
      return;
    }
    if (mounted.current && id === reportNow.current) setReportParam('', 'replace');
  };

  const rows = reports ?? [];

  if (loadFailed(sessionsQuery)) {
    return (
      <div className="wrap">
        <LoadError what="the sessions" onRetry={sessionsQuery.refetch} />
      </div>
    );
  }

  return (
    <div className="wrap">
      {confirmDialog}
      <div className="filters">
        <FilterMenu
          prefix="Session: "
          value={sessionId}
          onChange={setSessionId}
          icon
          options={list.map((s) => ({ value: s.id, label: s.name }))}
        />
      </div>
      <div className="split" style={{ gridTemplateColumns: '1fr 1.1fr' }}>
        <div className="card">
          <div className="card-h">
            <h3>Reports</h3>
            <span className="cs">· {rows.length}</span>
            <button type="button" className="btn pri sm" style={{ marginLeft: 'auto' }} disabled={!sessionId || create.isPending} onClick={generate}>
              <Icon name="plus" />
              Generate
            </button>
          </div>
          <div className="card-b" style={{ padding: '8px 2px 4px' }}>
            <table className="tbl tbl-cards">
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Formats</th>
                  <th>Status</th>
                  <th className="tright">Generated</th>
                  <th className="tright">Actions</th>
                </tr>
              </thead>
              <tbody>
                {loadFailed(reportsQuery) ? (
                  <tr>
                    <td colSpan={5}>
                      <LoadError what="the reports" onRetry={refetch} />
                    </td>
                  </tr>
                ) : sessionsQuery.isLoading || (sessionId && reportsQuery.isLoading) ? (
                  <tr>
                    <td colSpan={5} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                      Loading...
                    </td>
                  </tr>
                ) : !sessionId ? (
                  <tr>
                    <td colSpan={5} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                      No sessions yet. Reports are made from a session.
                    </td>
                  </tr>
                ) : rows.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                      No reports yet. Generate one from this session.
                    </td>
                  </tr>
                ) : (
                  rows.map((r) => (
                    <tr
                      key={r.id}
                      className={r.id === reportParam ? 'row sel' : undefined}
                      aria-current={r.id === reportParam ? 'true' : undefined}
                    >
                      <td>
                        <span className="nn" style={{ fontWeight: 510 }}>
                          {r.title}
                        </span>
                      </td>
                      <td data-label="Formats">
                        {(Object.keys(r.artifacts) as ReportFormat[]).length
                          ? (Object.keys(r.artifacts) as ReportFormat[]).map((f) => (
                              <a key={f} className="fmt" href={fileDownloadUrl(r.artifacts[f] as string)}>
                                {f.toUpperCase()}
                              </a>
                            ))
                          : r.formats.map((f) => (
                              <span key={f} className="fmt">
                                {f.toUpperCase()}
                              </span>
                            ))}
                      </td>
                      <td data-label="Status">
                        {r.status === 'ready' ? (
                          <span className="status ok">Ready</span>
                        ) : (
                          <span className="meta">{r.status === 'generating' ? 'Generating…' : r.status}</span>
                        )}
                      </td>
                      <td className="tright meta" data-label="Generated">
                        {timeAgo(r.createdAt)}
                      </td>
                      <td className="tright" data-label="Actions">
                        <div className="row-actions flex justify-end gap-3">
                          <button
                            type="button"
                            className="font-mono text-[11px] text-faint hover:text-[color:var(--crit)] disabled:opacity-50"
                            data-tip="Delete report"
                            disabled={remove.isPending && remove.variables === r.id}
                            onClick={() =>
                              confirm({
                                title: 'Delete report',
                                body: `Delete "${r.title}"? This cannot be undone.`,
                                action: 'Delete',
                                run: () => void deleteReport(r.id),
                              })
                            }
                          >
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="doc">
          <h4>{session ? `${session.client} / ${session.name}` : 'Assessment report'}</h4>
          <div className="by">
            Prepared by REDCELL · {recorded ? `${recorded.length} findings` : '-'}
          </div>
          <h5>Executive summary</h5>
          {!recorded
            ? '-'
            : recorded.length > 0
              ? `The assessment recorded ${recorded.length} findings across ${session?.targets.length || 'the'} target(s), including ${severe} of critical or high severity that warrant prompt remediation.`
              : 'No findings recorded for this session yet.'}
          <h5>Findings by priority</h5>
          {loadFailed(findingsQuery) ? (
            <LoadError what="the findings" onRetry={findingsQuery.refetch} />
          ) : top.length === 0 ? (
            <div className="meta">Nothing to report.</div>
          ) : (
            top.map((f) => (
              <Link
                className="findline phone:min-h-[var(--rc-tap-min)]"
                key={f.id}
                to={`/findings?session=${encodeURIComponent(sessionId)}&finding=${encodeURIComponent(f.id)}`}
              >
                <span className="sev" style={{ width: 8, height: 8, borderRadius: '50%', background: sevVar(f.severity) }} />
                <span className="ft">{f.title}</span>
                <span className="mono" style={{ color: 'var(--tx-3)' }}>
                  {f.cvss.toFixed(1)}
                </span>
              </Link>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
