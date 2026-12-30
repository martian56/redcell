import { useNavigate } from 'react-router-dom';
import { useSessions } from '@/features/hooks';
import { newestActivityFirst } from '@/lib/lastActive';
import { oneOf, useUrlState } from '@/lib/urlState';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { sessionGroup } from '@/lib/sessionState';
import { SessionRow, FilterMenu, sessionHref } from './shared';

const STATUSES = ['all', 'planning', 'active', 'idle', 'archived'] as const;
const KINDS = ['all', 'general', 'network', 'osint', 'mobile', 'code'] as const;

export function SessionsPage() {
  const nav = useNavigate();
  const query = useSessions();
  const { data: sessions, isLoading } = query;
  const [status, setStatus] = useUrlState<string>('status', { default: 'all', parse: oneOf(STATUSES), history: 'replace' });
  const [kind, setKind] = useUrlState<string>('type', { default: 'all', parse: oneOf(KINDS), history: 'replace' });
  const [q, setQ] = useUrlState('q', { default: '', debounce: 250 });
  const needle = q.trim().toLowerCase();

  const rows = (sessions ?? []).filter(
    (s) =>
      (status === 'all' || sessionGroup(s) === status) &&
      (kind === 'all' || s.kind === kind) &&
      (!needle || [s.name, s.client ?? '', ...(s.targets ?? [])].join(' ').toLowerCase().includes(needle)),
  );

  return (
    <div className="wrap">
      <div className="filters">
        <input
          className="input w-[240px] phone:w-full phone:basis-full"
          aria-label="Filter sessions"
          data-unsaved={false}
          placeholder="Filter sessions"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <FilterMenu
          prefix="Status: "
          value={status}
          onChange={setStatus}
          icon
          options={[
            { value: 'all', label: 'All' },
            { value: 'planning', label: 'Planning' },
            { value: 'active', label: 'Active' },
            { value: 'idle', label: 'Idle' },
            { value: 'archived', label: 'Archived' },
          ]}
        />
        <FilterMenu
          prefix="Type: "
          value={kind}
          onChange={setKind}
          options={[
            { value: 'all', label: 'All' },
            { value: 'general', label: 'General' },
            { value: 'network', label: 'Network' },
            { value: 'osint', label: 'OSINT' },
            { value: 'mobile', label: 'Mobile' },
            { value: 'code', label: 'Code scan' },
          ]}
        />
      </div>
      <div className="card">
        <div className="card-b" style={{ padding: '12px 2px 4px' }}>
          <table className="tbl tbl-cards">
            <thead>
              <tr>
                <th>Session</th>
                <th>Type</th>
                <th>Status</th>
                <th>Findings</th>
                <th>Targets</th>
                <th>Model</th>
                <th className="tright">Last active</th>
                <th className="tright">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loadFailed(query) ? (
                <tr>
                  <td colSpan={8}>
                    <LoadError what="the sessions" onRetry={query.refetch} />
                  </td>
                </tr>
              ) : isLoading ? (
                <tr>
                  <td colSpan={8} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    Loading sessions…
                  </td>
                </tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    No sessions match.
                  </td>
                </tr>
              ) : (
                newestActivityFirst(rows).map((s) => <SessionRow key={s.id} s={s} onOpen={() => nav(sessionHref(s))} />)
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
