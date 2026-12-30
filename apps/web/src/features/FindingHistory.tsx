import type { FindingHistoryAction } from '@redcell/api-client';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { useFindingHistory } from '@/features/hooks';
import { FINDING_FIELD_LABELS, findingStatusLabel } from '@/features/findingStatus';
import { hhmmss, shortDate } from '@/lib/format';

const ACTION_LABELS: Record<FindingHistoryAction, string> = {
  created: 'Created finding',
  edited: 'Edited finding',
  status_changed: 'Status changed',
};

function formatValue(field: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return 'None';
  if (field === 'status' && typeof value === 'string') return findingStatusLabel(value);
  if (field === 'severity' && typeof value === 'string') {
    return value.charAt(0).toUpperCase() + value.slice(1);
  }
  if (Array.isArray(value)) return value.length ? value.join(', ') : 'None';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

function formatWhen(iso: string): string {
  const date = shortDate(iso);
  const time = hhmmss(iso);
  if (!date && time.includes('NaN')) return iso;
  return date ? `${date}, ${time}` : time;
}

export function FindingHistory({ findingId }: { findingId: string | null }) {
  const query = useFindingHistory(findingId);

  if (!findingId) return null;

  return (
    <section aria-label="Finding history" className="mt-4 border-t border-border pt-3">
      <div className="mb-2 font-mono text-[9.5px] font-bold uppercase tracking-wider text-accent">
        History
      </div>

      {query.isLoading ? (
        <div role="status" className="py-1 text-xs text-faint">
          Loading history...
        </div>
      ) : loadFailed(query) ? (
        <LoadError what="the finding history" onRetry={query.refetch} />
      ) : !query.data || query.data.length === 0 ? (
        <div className="py-1 text-xs text-faint">No changes recorded yet.</div>
      ) : (
        <ol className="m-0 flex list-none flex-col gap-2.5 p-0">
          {query.data.map((entry) => {
            const fields = Object.entries(entry.changes);
            return (
              <li
                key={entry.id}
                className="rounded-[var(--radius)] border border-border bg-bg px-3 py-2 text-xs"
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span className="font-semibold text-text">
                    {ACTION_LABELS[entry.action] ?? entry.action}
                  </span>
                  <span className="font-mono text-[11px] text-muted">{entry.actor}</span>
                  <span className="ml-auto font-mono text-[10.5px] text-faint phone:ml-0" title={entry.createdAt}>
                    {formatWhen(entry.createdAt)}
                  </span>
                </div>
                {fields.length > 0 ? (
                  <dl className="m-0 mt-1.5 flex flex-col gap-1">
                    {fields.map(([field, diff]) => (
                      <div
                        key={field}
                        className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 text-[11.5px] min-w-0"
                      >
                        <dt className="font-mono text-[10.5px] uppercase tracking-wider text-faint">
                          {FINDING_FIELD_LABELS[field] ?? field}:
                        </dt>
                        <dd className="m-0 min-w-0 break-words text-muted">
                          <span>{formatValue(field, diff.from)}</span>
                          <span aria-hidden="true" className="mx-1 whitespace-nowrap text-faint">
                            {'→'}
                          </span>
                          <span className="text-text">{formatValue(field, diff.to)}</span>
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
