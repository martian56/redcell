import type { Agent, Run } from '@redcell/api-client';
import { fmtCost, fmtShort } from '@/lib/format';
import { spendParts } from '@/features/usage';

export function SpendLine({ root, executors, run }: { root: Agent | null; executors: Agent[]; run: Run | undefined }) {
  const parts = spendParts(root, executors, run);
  const shown = parts.reduce((sum, p) => ({ tokens: sum.tokens + p.tokens, cost: sum.cost + p.cost }), { tokens: 0, cost: 0 });
  const total = { tokens: Math.max(run?.tokens ?? 0, shown.tokens), cost: Math.max(run?.costUsd ?? 0, shown.cost) };
  if (!total.tokens && !total.cost) return null;
  return (
    <div className="@container flex-none">
      <dl
        aria-label="Tokens and cost of this run"
        className="flex flex-wrap gap-x-4 gap-y-1 border-b border-border px-3 py-2 text-[11px]"
      >
        {[{ key: 'total', label: 'Run', ...total }, ...parts].map((p) => (
          <div key={p.key} className="flex items-baseline gap-1.5">
            <dt className="text-faint">{p.label}</dt>
            <dd className="flex gap-1.5 font-mono text-[10.5px] tabular-nums text-muted">
              <span className={p.cost ? 'hidden @lg:inline' : undefined}>{fmtShort(p.tokens)}</span>
              {p.cost ? <span>{fmtCost(p.cost)}</span> : null}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
