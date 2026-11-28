import { Fragment, useState } from 'react';
import { useUI } from '@/store/ui';
import { useProxy, useFindings, useBindEvidence } from '@/features/hooks';
import { timeAgo } from '@/lib/format';
import { Empty, Spinner, Button } from '@/components/ui/primitives';
import { Dropdown } from '@/components/ui/Dropdown';
import type { ProxyEntry } from '@redcell/api-client';

const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

function statusTone(status: number): string {
  if (status >= 500) return 'var(--color-crit)';
  if (status >= 400) return 'var(--color-med)';
  return 'var(--color-live)';
}

function DetailBlock({ label, text }: { label: string; text: string | null | undefined }) {
  if (!text) return null;
  return (
    <div className="mb-2">
      <div className="mb-1 font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint">{label}</div>
      <pre className="max-h-48 overflow-auto rounded border border-border bg-bg p-2 font-mono text-[11px] text-muted whitespace-pre-wrap break-all">
        {text}
      </pre>
    </div>
  );
}

function EntryDetail({ entry, sessionId }: { entry: ProxyEntry; sessionId: string }) {
  const { data: findings } = useFindings(sessionId);
  const bind = useBindEvidence(sessionId);

  const findingOptions = (findings ?? [])
    .filter((f) => f.status !== 'dismissed')
    .map((f) => ({ value: f.id, label: `${f.severity.toUpperCase()}: ${f.title}` }));

  return (
    <tr>
      <td colSpan={7} className="bg-panel2 px-4 py-3">
        <div className="flex items-center gap-2 mb-3">
          {entry.findingId && (
            <span className="rounded bg-accent-dim px-2 py-0.5 font-mono text-[10px] font-bold text-accent-ink">
              EVIDENCE
            </span>
          )}
          {!entry.findingId && findingOptions.length > 0 && (
            <Dropdown
              options={findingOptions}
              onChange={(fid) => bind.mutate({ findingId: fid, entryIds: [entry.id] })}
              trigger={
                <Button variant="subtle" className="h-6 px-2 text-[11px]">
                  Bind to finding
                </Button>
              }
              width={320}
            />
          )}
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <DetailBlock label="Request Headers" text={entry.requestHeaders} />
            <DetailBlock label="Request Body" text={entry.requestBody} />
          </div>
          <div>
            <DetailBlock label="Response Headers" text={entry.responseHeaders} />
            <DetailBlock label="Response Body" text={entry.responseBody} />
          </div>
        </div>
        {!entry.requestHeaders && !entry.requestBody && !entry.responseHeaders && !entry.responseBody && (
          <div className="text-xs text-faint">No detailed traffic captured for this entry.</div>
        )}
      </td>
    </tr>
  );
}

export function ProxyPanel() {
  const engId = useUI((s) => s.activeSessionId);
  const { data, isLoading } = useProxy(engId);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!data || data.length === 0) return <Empty>No proxy activity yet.</Empty>;

  return (
    <div className="h-full overflow-auto">
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr>
            <th className={th}>#</th>
            <th className={th}>Method</th>
            <th className={th}>URL</th>
            <th className={th}>Status</th>
            <th className={th}>Type</th>
            <th className={th}>Len</th>
            <th className={th}>When</th>
          </tr>
        </thead>
        <tbody>
          {data.map((p) => (
            <Fragment key={p.id}>
              <tr
                onClick={() => setExpandedId(expandedId === p.id ? null : p.id)}
                className="cursor-pointer border-b border-border hover:bg-panel2"
              >
                <td className="px-3 py-2 font-mono text-[11px] text-faint">
                  {p.id}
                  {p.findingId && (
                    <span className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-accent" title="Bound to finding" />
                  )}
                </td>
                <td className="px-3 py-2 font-mono text-muted">{p.method}</td>
                <td className="max-w-[300px] truncate px-3 py-2 font-mono text-faint">{p.url}</td>
                <td className="px-3 py-2">
                  <span
                    className="rounded-[4px] px-2 py-0.5 font-mono text-[10.5px] font-extrabold"
                    style={{
                      color: statusTone(p.status),
                      backgroundColor: `color-mix(in srgb, ${statusTone(p.status)} 16%, transparent)`,
                    }}
                  >
                    {p.status}
                  </span>
                </td>
                <td className="px-3 py-2 font-mono text-[11px] text-faint">{p.contentType || ''}</td>
                <td className="px-3 py-2 font-mono tabular-nums text-muted">{p.length}</td>
                <td className="px-3 py-2 font-mono text-[11px] text-faint">{timeAgo(p.ts)}</td>
              </tr>
              {expandedId === p.id && engId && (
                <EntryDetail entry={p} sessionId={engId} />
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}
