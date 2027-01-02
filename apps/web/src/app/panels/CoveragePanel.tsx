import { useUI } from '@/store/ui';
import { useCoverageStats, useCoverageHosts } from '@/features/hooks';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';

const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

function Ring({ pct }: { pct: number }) {
  const r = 36;
  const c = 2 * Math.PI * r;
  const filled = (pct / 100) * c;
  const color = pct >= 75 ? 'var(--green)' : pct >= 40 ? 'var(--amber)' : 'var(--red)';
  return (
    <svg viewBox="0 0 80 80" className="h-20 w-20">
      <circle cx="40" cy="40" r={r} fill="none" stroke="var(--border)" strokeWidth="6" />
      <circle
        cx="40"
        cy="40"
        r={r}
        fill="none"
        stroke={color}
        strokeWidth="6"
        strokeDasharray={`${filled} ${c - filled}`}
        strokeDashoffset={c / 4}
        strokeLinecap="round"
      />
      <text x="40" y="40" textAnchor="middle" dominantBaseline="central" className="fill-text text-sm font-bold">
        {pct}%
      </text>
    </svg>
  );
}

export function CoveragePanel() {
  const engId = useUI((s) => s.activeSessionId);
  const statsQuery = useCoverageStats(engId);
  const hostsQuery = useCoverageHosts(engId);
  const { data: stats, isLoading: statsLoading } = statsQuery;
  const { data: hosts, isLoading: hostsLoading } = hostsQuery;

  if (loadFailed(statsQuery) || loadFailed(hostsQuery)) {
    return <LoadError what="the coverage" onRetry={() => Promise.all([statsQuery.refetch(), hostsQuery.refetch()])} />;
  }

  if (statsLoading || hostsLoading)
    return (
      <div className="grid h-full place-items-center">
        <Spinner />
      </div>
    );

  if (!stats) return <Empty>No coverage data yet.</Empty>;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex items-center gap-6 border-b border-border px-4 py-3">
        <Ring pct={stats.coveragePct} />
        <div className="flex flex-col gap-1">
          <span className="font-mono text-lg font-bold text-text">{stats.coveragePct}% Coverage</span>
          <span className="text-xs text-muted">
            {stats.testedHosts}/{stats.totalHosts} hosts tested
          </span>
          <span className="text-xs text-faint">{stats.totalHits} total tool executions</span>
        </div>
      </div>
      <div className="flex-1 overflow-auto">
        {(!hosts || hosts.length === 0) ? (
          <Empty>No hosts mapped yet.</Empty>
        ) : (
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr>
                <th className={th}>Status</th>
                <th className={th}>Host</th>
                <th className={th}>IP</th>
                <th className={th}>Tools</th>
                <th className={th}>Hits</th>
              </tr>
            </thead>
            <tbody>
              {hosts.map((h) => (
                <tr key={h.hostId} className="border-b border-border align-top hover:bg-panel2">
                  <td className="px-3 py-2">
                    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                      <span
                        aria-hidden="true"
                        className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ background: h.tested ? 'var(--green)' : 'var(--red)' }}
                      />
                      <span>{h.tested ? 'Tested' : 'Not tested'}</span>
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-text">{h.host}</td>
                  <td className="px-3 py-2 font-mono text-faint">{h.ip ?? ''}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      {h.tools.map((t) => (
                        <span key={t} className="rounded bg-elev px-1.5 py-0.5 text-[10px] text-muted">
                          {t}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-3 py-2 font-mono text-faint">{h.hits || ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
