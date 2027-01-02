import { useEffect, useMemo, useRef, useState } from 'react';
import { useUI } from '@/store/ui';
import { useAttackSurface } from '@/features/hooks';
import { useUrlState } from '@/lib/urlState';
import { filterHosts, hostSources } from '@/features/panelFilters';
import { Empty, Spinner } from '@/components/ui/primitives';
import { FilterCount } from '@/components/ui/FilterCount';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Select } from '@/components/ui/Dropdown';
import { HostDetail } from './HostDetail';

const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

export function AttackSurfacePanel() {
  const engId = useUI((s) => s.activeSessionId);
  const query = useAttackSurface(engId);
  const { data, isLoading } = query;
  const [q, setQ] = useUrlState('hostQuery', { default: '', debounce: 250 });
  const [sourceParam, setSource] = useUrlState('hostSource', { default: '', history: 'replace' });
  const [openId, setOpenId] = useState<string | null>(null);
  const returnTo = useRef<string | null>(null);
  const rows = useRef(new Map<string, HTMLTableRowElement>());

  const sources = useMemo(() => hostSources(data ?? []), [data]);
  const source = sources.includes(sourceParam) ? sourceParam : '';
  const filtered = useMemo(() => filterHosts(data ?? [], source, q), [data, source, q]);
  const isFiltered = Boolean(q.trim() || source);
  const open = openId ? (data ?? []).find((h) => h.id === openId) ?? null : null;

  useEffect(() => {
    if (open || !returnTo.current) return;
    rows.current.get(returnTo.current)?.focus();
    returnTo.current = null;
  }, [open]);

  if (loadFailed(query)) return <LoadError what="the hosts" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!data || data.length === 0) return <Empty>No hosts mapped yet.</Empty>;

  if (open) {
    return (
      <HostDetail
        host={open}
        sessionId={engId}
        onBack={() => {
          returnTo.current = open.id;
          setOpenId(null);
        }}
      />
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none items-center gap-2 border-b border-border bg-bg2 px-3 py-1.5 phone:flex-wrap">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          data-unsaved={false}
          placeholder="Filter hosts..."
          aria-label="Filter hosts"
          className="h-7 min-w-0 flex-1 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-text outline-none placeholder:text-faint focus:border-accent"
        />
        {(sources.length > 1 || source) && (
          <div className="w-32 flex-none">
            <Select
              value={source}
              onChange={setSource}
              placeholder="Source"
              className="!h-7 !py-0 !text-[11px]"
              options={[{ value: '', label: 'All sources' }, ...sources.map((s) => ({ value: s, label: s }))]}
            />
          </div>
        )}
        <FilterCount shown={filtered.length} total={data.length} filtered={isFiltered} noun="hosts" />
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
      <table className="w-full border-collapse text-xs tbl-cards panel-cards">
        <thead>
          <tr>
            <th className={th}>Host</th>
            <th className={th}>IP</th>
            <th className={th}>Ports</th>
            <th className={th}>Tech</th>
            <th className={th}>Source</th>
          </tr>
        </thead>
        <tbody>
          {filtered.map((h) => (
            <tr
              key={h.id}
              ref={(el) => {
                if (el) rows.current.set(h.id, el);
                else rows.current.delete(h.id);
              }}
              tabIndex={0}
              onClick={() => setOpenId(h.id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  setOpenId(h.id);
                }
              }}
              className="cursor-pointer border-b border-border align-top hover:bg-panel2 focus-visible:bg-panel2 focus-visible:outline-offset-[-2px]"
            >
              <td className="px-3 py-2 font-mono text-text">{h.host}</td>
              <td className="px-3 py-2 font-mono text-faint" data-label="IP">{h.ip ?? '-'}</td>
              <td className="px-3 py-2 font-mono text-muted" data-label="Ports">{h.ports.map((p) => p.port).join(', ')}</td>
              <td className="px-3 py-2" data-label="Tech">
                {h.tech.length > 0 ? (
                  <div className="flex flex-wrap gap-1 phone:justify-end">
                    {h.tech.map((t) => (
                      <span key={t} className="rounded bg-elev px-1.5 py-0.5 text-[10px] text-muted">
                        {t}
                      </span>
                    ))}
                  </div>
                ) : null}
              </td>
              <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="Source">{h.source}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {filtered.length === 0 ? <Empty>No hosts match the filter.</Empty> : null}
      </div>
    </div>
  );
}
