import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotificationList,
} from '@/features/hooks';
import { oneOf, useUrlState } from '@/lib/urlState';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { NotificationRow } from '../NotificationsBell';
import { FilterMenu } from './shared';

const PAGE = 50;
const MOST = 500;
const SHOW = ['all', 'unread'] as const;
const KINDS: Record<string, { label: string; kinds?: string }> = {
  all: { label: 'All' },
  runs: { label: 'Runs', kinds: 'run_completed,run_failed' },
  questions: { label: 'Questions', kinds: 'operator_question' },
  approvals: { label: 'Approvals', kinds: 'operator_approval' },
  findings: { label: 'Findings', kinds: 'finding' },
  reports: { label: 'Reports', kinds: 'report_ready,report_failed' },
  infrastructure: { label: 'Infrastructure', kinds: 'infra' },
  updates: { label: 'Updates', kinds: 'update_available' },
};

export function NotificationsPage() {
  const [show, setShow] = useUrlState<string>('show', { default: 'all', parse: oneOf(SHOW), history: 'replace' });
  const [kind, setKind] = useUrlState<string>('kind', { default: 'all', parse: oneOf(Object.keys(KINDS)), history: 'replace' });
  const [limit, setLimit] = useState(PAGE);
  const kinds = KINDS[kind]?.kinds;
  const query = useNotificationList({
    limit,
    ...(show === 'unread' ? { unread: true } : {}),
    ...(kinds ? { kind: kinds } : {}),
  });
  const { data: feed, isLoading } = query;
  const markRead = useMarkNotificationRead();
  const markAll = useMarkAllNotificationsRead();
  const navigate = useNavigate();

  const items = feed?.items ?? [];
  const unread = feed?.unread ?? 0;

  return (
    <div className="wrap">
      <div className="filters">
        <FilterMenu
          prefix="Show: "
          value={show}
          onChange={setShow}
          icon
          options={[
            { value: 'all', label: 'All' },
            { value: 'unread', label: 'Unread' },
          ]}
        />
        <FilterMenu
          prefix="Kind: "
          value={kind}
          onChange={setKind}
          options={Object.entries(KINDS).map(([value, k]) => ({ value, label: k.label }))}
        />
        <div className="grow" />
        <button
          type="button"
          className="btn sm"
          disabled={unread === 0}
          onClick={() => markAll.mutate()}
        >
          Mark all read
        </button>
      </div>
      <div className="card">
        <div className="card-b" style={{ padding: 0 }}>
          {loadFailed(query) ? (
            <LoadError what="the notifications" onRetry={query.refetch} />
          ) : isLoading ? (
            <div className="meta" style={{ padding: '22px', textAlign: 'center' }}>
              Loading…
            </div>
          ) : items.length === 0 ? (
            <div className="meta" style={{ padding: '22px', textAlign: 'center' }}>
              {show === 'all' && kind === 'all'
                ? 'No notifications yet. Runs, findings and reports show up here.'
                : 'No notifications match.'}
            </div>
          ) : (
            items.map((n) => (
              <NotificationRow
                key={n.id}
                n={n}
                onOpen={(x) => {
                  markRead.mutate(x.id);
                  if (x.link) navigate(`/${x.link}`);
                }}
              />
            ))
          )}
        </div>
      </div>
      {items.length >= limit && limit < MOST ? (
        <button type="button" className="btn sm" style={{ margin: '12px auto 0' }} onClick={() => setLimit(limit + PAGE)}>
          Show more
        </button>
      ) : null}
    </div>
  );
}
