import { useUI } from '@/store/ui';
import { useLoot } from '@/features/hooks';
import { TimeAgo } from '@/components/ui/TimeAgo';
import { oneOf, useUrlState } from '@/lib/urlState';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Select } from '@/components/ui/Dropdown';
import { toast } from '@/components/ui/toast';
import { copyText } from '@/lib/clipboard';
import { LOOT_KIND_TONE as KIND_TONE } from '@/lib/loot';

const LOOT_KINDS = ['credential', 'token', 'hash', 'key', 'file', 'other'];

async function copyValue(value: string) {
  if (!value) return;
  if (await copyText(value)) toast('Copied to clipboard', 'success');
}

const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';

export function LootPanel() {
  const engId = useUI((s) => s.activeSessionId);
  const query = useLoot(engId);
  const { data, isLoading } = query;
  const [kind, setKind] = useUrlState('lootKind', { default: '', parse: oneOf(LOOT_KINDS), history: 'replace' });
  const [q, setQ] = useUrlState('lootQuery', { default: '', debounce: 250 });

  if (loadFailed(query)) return <LoadError what="the loot" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!data || data.length === 0) return <Empty>No loot collected yet.</Empty>;

  const needle = q.trim().toLowerCase();
  const filtered = data.filter((l) => {
    if (kind && l.kind !== kind) return false;
    if (!needle) return true;
    return (
      (l.label ?? '').toLowerCase().includes(needle) ||
      (l.source ?? '').toLowerCase().includes(needle)
    );
  });

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-none items-center gap-2 border-b border-border bg-bg2 px-3 py-1.5">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          data-unsaved={false}
          placeholder="Filter loot..."
          aria-label="Filter loot..."
          className="h-7 min-w-0 flex-1 rounded-[var(--radius)] border border-border bg-bg px-2 text-[11px] text-text outline-none placeholder:text-faint focus:border-accent phone:min-h-[var(--rc-tap-min)]"
        />
        <div className="w-32 flex-none">
          <Select
            value={kind}
            onChange={setKind}
            placeholder="Kind"
            className="!h-7 !py-0 !text-[11px]"
            options={[
              { value: '', label: 'All kinds' },
              ...LOOT_KINDS.map((k) => ({ value: k, label: k })),
            ]}
          />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
      <table className="w-full border-collapse text-xs tbl-cards panel-cards">
        <thead>
          <tr>
            <th className={th}>Kind</th>
            <th className={th}>Label</th>
            <th className={th}>Value</th>
            <th className={th}>Source</th>
            <th className={th}>When</th>
          </tr>
        </thead>
        <tbody>
          {filtered.map((l) => (
            <tr key={l.id} className="border-b border-border hover:bg-panel2">
              <td className="px-3 py-2" data-label="Kind">
                <span
                  className="rounded-[4px] px-2 py-0.5 font-mono text-[10px] font-bold uppercase"
                  style={{
                    color: KIND_TONE[l.kind],
                    backgroundColor: `color-mix(in srgb, ${KIND_TONE[l.kind]} 16%, transparent)`,
                  }}
                >
                  {l.kind}
                </span>
              </td>
              <td className="px-3 py-2 font-mono text-text" data-label="Label">{l.label}</td>
              <td className="px-3 py-2 panel-card-stack" data-label="Value">
                {l.value ? (
                  <button
                    type="button"
                    data-tip={`${l.value}\n\nClick to copy`}
                    aria-label="Copy value to clipboard"
                    onClick={() => void copyValue(l.value)}
                    className="block max-w-[180px] cursor-pointer truncate text-left font-mono text-faint hover:text-text phone:flex phone:min-h-[var(--rc-tap-min)] phone:w-full phone:max-w-none phone:items-center phone:whitespace-normal phone:break-all phone:py-1"
                  >
                    {l.value}
                  </button>
                ) : (
                  <span className="font-mono text-faint">-</span>
                )}
              </td>
              <td className="px-3 py-2 font-mono text-[11px] text-muted" data-label="Source">{l.source}</td>
              <td className="px-3 py-2 font-mono text-[11px] text-faint" data-label="When" data-tip={new Date(l.ts).toLocaleString()}><TimeAgo iso={l.ts} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      {filtered.length === 0 ? <Empty>No loot matches the filter.</Empty> : null}
      </div>
    </div>
  );
}
