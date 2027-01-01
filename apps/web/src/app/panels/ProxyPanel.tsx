import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { oneOf, useUrlState } from '@/lib/urlState';
import { useUI } from '@/store/ui';
import { useProxy, useFindings, useBindEvidence } from '@/features/hooks';
import { filterProxyEntries, NO_STATUS, OTHER_METHOD, PROXY_METHODS, PROXY_STATUS_BUCKETS } from '@/features/panelFilters';
import { copyText } from '@/lib/clipboard';
import { toCurl } from '@/lib/curl';
import { TimeAgo } from '@/components/ui/TimeAgo';
import { onActivate } from '@/lib/onActivate';
import { Empty, Spinner } from '@/components/ui/primitives';
import { FilterCount } from '@/components/ui/FilterCount';
import { Icon } from '@/components/ui/Icon';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Dropdown, Select } from '@/components/ui/Dropdown';
import type { ProxyEntry } from '@redcell/api-client';

const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

function statusTone(status: number): string {
  if (status >= 500) return 'var(--color-crit)';
  if (status >= 400) return 'var(--color-med)';
  return 'var(--color-live)';
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [clicks, setClicks] = useState(0);
  const copied = clicks > 0;

  useEffect(() => {
    if (!clicks) return;
    const timer = setTimeout(() => setClicks(0), 1500);
    return () => clearTimeout(timer);
  }, [clicks]);

  return (
    <button
      type="button"
      aria-label={copied ? label.replace('Copy', 'Copied') : label}
      data-tip={label}
      className="flex h-6 w-6 flex-none items-center justify-center rounded text-faint transition-colors hover:bg-elev hover:text-text phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)]"
      onClick={() => void copyText(text).then((ok) => setClicks((n) => (ok ? n + 1 : 0)))}
    >
      <Icon name={copied ? 'check' : 'copy'} className={copied ? 'h-3.5 w-3.5 text-accent' : 'h-3.5 w-3.5'} />
    </button>
  );
}

function DetailBlock({ label, text }: { label: string; text: string | null | undefined }) {
  if (!text) return null;
  return (
    <div className="mb-2">
      <div className="mb-1 flex items-center justify-between gap-2">
        <div className="font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint">{label}</div>
        <CopyButton text={text} label={`Copy ${label.toLowerCase()}`} />
      </div>
      <pre className="max-h-48 overflow-auto rounded border border-border bg-bg p-2 font-mono text-[11px] text-muted whitespace-pre-wrap break-all">
        {text}
      </pre>
    </div>
  );
}

function CopyCurlButton({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => {
    if (timer.current !== undefined) window.clearTimeout(timer.current);
  }, []);

  return (
    <button
      type="button"
      onClick={() => {
        void copyText(command).then((ok) => {
          if (!ok) return;
          setCopied(true);
          if (timer.current !== undefined) window.clearTimeout(timer.current);
          timer.current = window.setTimeout(() => setCopied(false), 1500);
        });
      }}
      className="inline-flex h-6 select-none items-center gap-1.5 rounded-[var(--radius)] border border-transparent bg-elev px-2 text-[11px] font-semibold text-text transition hover:brightness-110 phone:min-h-[var(--rc-tap-min)] phone:px-3 phone:text-xs"
    >
      <Icon name={copied ? 'check' : 'copy'} className={copied ? 'h-3 w-3 text-accent' : 'h-3 w-3'} />
      {copied ? 'Copied' : 'Copy as curl'}
    </button>
  );
}

function EntryDetail({ entry, sessionId }: { entry: ProxyEntry; sessionId: string }) {
  const { data: findings } = useFindings(sessionId);
  const bind = useBindEvidence(sessionId);
  const curl = toCurl(entry);

  const findingOptions = (findings ?? [])
    .filter((f) => f.status !== 'dismissed')
    .map((f) => ({ value: f.id, label: `${f.severity.toUpperCase()}: ${f.title}` }));

  return (
    <tr className="panel-card-detail">
      <td colSpan={7} className="bg-panel2 p-0">
        <div className="max-w-full overflow-hidden px-4 py-3 phone:px-3">
          <div className="flex flex-wrap items-center gap-2 mb-3">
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
                  <span className="inline-flex h-6 select-none items-center gap-2 rounded-[var(--radius)] border border-transparent bg-elev px-2 text-[11px] font-semibold text-text transition hover:brightness-110 phone:min-h-[var(--rc-tap-min)] phone:px-3 phone:text-xs">
                    Bind to finding
                  </span>
                }
                width={320}
              />
            )}
            {curl && <CopyCurlButton command={curl} />}
          </div>
          <div className="grid grid-cols-2 gap-4 phone:grid-cols-1">
            <div className="min-w-0">
              <DetailBlock label="Request Headers" text={entry.requestHeaders} />
              <DetailBlock label="Request Body" text={entry.requestBody} />
            </div>
            <div className="min-w-0">
              <DetailBlock label="Response Headers" text={entry.responseHeaders} />
              <DetailBlock label="Response Body" text={entry.responseBody} />
            </div>
          </div>
          {!entry.requestHeaders && !entry.requestBody && !entry.responseHeaders && !entry.responseBody && (
            <div className="text-xs text-faint">No detailed traffic captured for this entry.</div>
          )}
        </div>
      </td>
    </tr>
  );
}

const METHOD_OPTIONS = [
  { value: '', label: 'All methods' },
  ...PROXY_METHODS.map((m) => ({ value: m, label: m })),
  { value: OTHER_METHOD, label: 'Other' },
];

const STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  ...PROXY_STATUS_BUCKETS.map((s) => ({ value: s, label: s })),
  { value: NO_STATUS, label: 'No status' },
];

export function ProxyPanel() {
  const engId = useUI((s) => s.activeSessionId);
  const query = useProxy(engId);
  const { data, isLoading } = query;
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [q, setQ] = useUrlState('proxyQuery', { default: '', debounce: 250 });
  const [method, setMethod] = useUrlState('proxyMethod', { default: '', parse: oneOf(METHOD_OPTIONS.map((o) => o.value)), history: 'replace' });
  const [status, setStatus] = useUrlState('proxyStatus', { default: '', parse: oneOf(STATUS_OPTIONS.map((o) => o.value)), history: 'replace' });

  const filtered = useMemo(() => filterProxyEntries(data ?? [], method, q, status), [data, method, q, status]);
  const isFiltered = Boolean(q.trim() || method || status);

  if (loadFailed(query)) return <LoadError what="the traffic" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!data || data.length === 0) return <Empty>No proxy activity yet.</Empty>;

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none flex-wrap items-center gap-2 border-b border-border bg-bg2 px-3 py-1.5">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          data-unsaved={false}
          placeholder="Filter by URL..."
          aria-label="Filter by URL"
          className="h-7 min-w-0 flex-1 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-text outline-none placeholder:text-faint focus:border-accent phone:basis-full"
        />
        <div className="w-28 flex-none phone:flex-1">
          <Select
            value={method}
            onChange={setMethod}
            placeholder="Method"
            className="!h-7 !py-0 !text-[11px] phone:!h-auto phone:min-h-[var(--rc-tap-min)]"
            options={METHOD_OPTIONS}
          />
        </div>
        <div className="w-28 flex-none phone:flex-1">
          <Select
            value={status}
            onChange={setStatus}
            placeholder="Status"
            className="!h-7 !py-0 !text-[11px] phone:!h-auto phone:min-h-[var(--rc-tap-min)]"
            options={STATUS_OPTIONS}
          />
        </div>
        <FilterCount shown={filtered.length} total={data.length} filtered={isFiltered} noun="requests" />
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
      <table className="w-full border-collapse text-xs tbl-cards panel-cards">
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
          {filtered.map((p) => (
            <Fragment key={p.id}>
              <tr
                tabIndex={0}
                aria-expanded={expandedId === p.id}
                onClick={() => setExpandedId(expandedId === p.id ? null : p.id)}
                onKeyDown={onActivate(() => setExpandedId(expandedId === p.id ? null : p.id))}
                className="cursor-pointer border-b border-border hover:bg-panel2"
              >
                <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="#">
                  <span className="phone:inline-flex phone:items-center">
                    {p.id}
                    {p.findingId && (
                      <span className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-accent" title="Bound to finding" />
                    )}
                  </span>
                </td>
                <td className="px-3 py-2 font-mono text-muted" data-label="Method">{p.method}</td>
                <td className="max-w-[300px] truncate px-3 py-2 font-mono text-faint panel-card-stack panel-card-val" data-label="URL">{p.url}</td>
                <td className="px-3 py-2" data-label="Status">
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
                <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="Type">{p.contentType || ''}</td>
                <td className="px-3 py-2 font-mono tabular-nums text-muted" data-label="Len">{p.length}</td>
                <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="When" data-tip={new Date(p.ts).toLocaleString()}><TimeAgo iso={p.ts} /></td>
              </tr>
              {expandedId === p.id && engId && (
                <EntryDetail entry={p} sessionId={engId} />
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
      {filtered.length === 0 ? <Empty>No requests match the filter.</Empty> : null}
      </div>
    </div>
  );
}
