import { useEffect, useMemo, useRef, useState } from 'react';
import { useUI } from '@/store/ui';
import { useIntel } from '@/features/hooks';
import { useUrlState } from '@/lib/urlState';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Icon } from '@/components/ui/Icon';
import { copyText } from '@/lib/clipboard';
import { Select } from '@/components/ui/Dropdown';
import type { IntelEntity } from '@redcell/api-client';

const TYPE_TONE: Record<string, string> = {
  person: 'var(--color-accent)',
  email: 'var(--color-med)',
  username: 'var(--color-low)',
  org: 'var(--color-live)',
  profile: 'var(--color-med)',
  breach: 'var(--color-crit)',
  phone: 'var(--color-low)',
  domain: 'var(--color-live)',
  other: 'var(--color-faint)',
};

function tone(type: string): string {
  return TYPE_TONE[type] ?? 'var(--color-faint)';
}

function CopyValueButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => () => clearTimeout(timer.current), []);

  async function copy() {
    if (!(await copyText(value))) return;
    setCopied(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), 1500);
  }

  return (
    <button
      type="button"
      aria-label={copied ? `Copied ${value}` : `Copy ${value}`}
      onClick={() => void copy()}
      className="flex h-6 w-6 shrink-0 items-center justify-center self-center rounded text-faint transition-colors hover:bg-elev hover:text-text phone:h-[var(--rc-tap-min)] phone:w-[var(--rc-tap-min)]"
    >
      <Icon name={copied ? 'check' : 'copy'} className={copied ? 'h-3.5 w-3.5 text-accent' : 'h-3.5 w-3.5'} />
    </button>
  );
}

export function IntelPanel() {
  const sessionId = useUI((s) => s.activeSessionId);
  const query = useIntel(sessionId);
  const { data, isLoading } = query;
  const [q, setQ] = useUrlState('intelQuery', { default: '', debounce: 250 });
  const [typeParam, setType] = useUrlState('intelType', { default: '', history: 'replace' });

  const byId = useMemo(() => {
    const m = new Map<string, IntelEntity>();
    for (const e of data?.entities ?? []) m.set(e.id, e);
    return m;
  }, [data]);

  const types = useMemo(
    () => [...new Set((data?.entities ?? []).map((e) => e.type).filter((t) => t !== ''))].sort((a, b) => a.localeCompare(b)),
    [data],
  );
  const type = types.includes(typeParam) ? typeParam : '';

  const relationsFor = (id: string) =>
    (data?.relations ?? [])
      .map((r) =>
        r.fromId === id
          ? { label: r.label, other: byId.get(r.toId) }
          : r.toId === id
            ? { label: `${r.label} ←`, other: byId.get(r.fromId) }
            : null,
      )
      .filter((x): x is { label: string; other: IntelEntity } => !!x && !!x.other);

  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const g = new Map<string, IntelEntity[]>();
    for (const e of data?.entities ?? []) {
      if (type && e.type !== type) continue;
      if (needle) {
        const hit =
          (e.value ?? '').toLowerCase().includes(needle) ||
          (e.label ?? '').toLowerCase().includes(needle) ||
          (e.source ?? '').toLowerCase().includes(needle);
        if (!hit) continue;
      }
      if (!g.has(e.type)) g.set(e.type, []);
      g.get(e.type)!.push(e);
    }
    return [...g.entries()];
  }, [data, type, q]);

  if (loadFailed(query)) return <LoadError what="the intel" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!data || data.entities.length === 0)
    return <Empty>No intel yet. OSINT runs record people, emails, usernames, orgs, and breaches here.</Empty>;

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none items-center gap-2 border-b border-border bg-bg2 px-3 py-1.5">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          data-unsaved={false}
          placeholder="Filter intel..."
          aria-label="Filter intel"
          className="h-7 min-w-0 flex-1 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-text outline-none placeholder:text-faint focus:border-accent phone:min-h-[var(--rc-tap-min)]"
        />
        <div className="w-32 flex-none">
          <Select
            value={type}
            onChange={setType}
            placeholder="Type"
            className="!h-7 !py-0 !text-[11px] phone:min-h-[var(--rc-tap-min)]"
            options={[
              { value: '', label: 'All types' },
              ...types.map((t) => ({ value: t, label: t })),
            ]}
          />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-3">
      {groups.length === 0 ? <Empty>No intel matches the filter.</Empty> : groups.map(([groupType, ents]) => (
        <div key={groupType} className="mb-3">
          <div className="mb-1.5 flex items-center gap-2">
            <span
              className="rounded-[4px] px-2 py-0.5 font-mono text-[10px] font-bold uppercase"
              style={{ color: tone(groupType), backgroundColor: `color-mix(in srgb, ${tone(groupType)} 16%, transparent)` }}
            >
              {groupType}
            </span>
            <span className="font-mono text-[10px] text-faint">{ents.length}</span>
          </div>
          {ents.map((e) => {
            const rels = relationsFor(e.id);
            return (
              <div key={e.id} className="mb-1.5 rounded-[var(--radius)] border border-border bg-panel2 px-3 py-2">
                <div className="flex items-baseline gap-2">
                  <span className="min-w-0 flex-1 truncate font-mono text-xs text-text" data-tip={e.value}>
                    {e.value}
                  </span>
                  {e.source ? <span className="font-mono text-[10px] text-faint">{e.source}</span> : null}
                  <CopyValueButton value={e.value} />
                </div>
                {e.label ? <div className="mt-0.5 text-[11px] text-muted">{e.label}</div> : null}
                {rels.length ? (
                  <div className="mt-1 flex flex-col gap-0.5">
                    {rels.map((r, i) => (
                      <div key={i} className="font-mono text-[10.5px] text-faint">
                        <span className="text-muted">{r.label}</span> {r.other.value}
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ))}
      </div>
    </div>
  );
}
