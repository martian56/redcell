import type { Agent } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { TONE_COLOR, contextShare, contextShort, contextText, contextTone, hasContext } from '@/features/usage';

export function ContextBar({
  agent,
  compactAt,
  className,
}: {
  agent: Agent;
  compactAt?: number | null;
  className?: string;
}) {
  const share = contextShare(agent);
  const mark = compactAt && agent.contextWindow ? Math.min(1, compactAt / agent.contextWindow) : null;
  return (
    <span className={cn('relative block h-[3px] overflow-hidden rounded-full bg-[color-mix(in_srgb,var(--color-faint)_30%,transparent)]', className)} aria-hidden="true">
      {share !== null ? (
        <span
          className="absolute inset-y-0 left-0 rounded-full"
          style={{ width: `${Math.max(2, share * 100)}%`, backgroundColor: TONE_COLOR[contextTone(agent, compactAt)] }}
        />
      ) : null}
      {mark !== null ? <span className="absolute inset-y-0 w-px bg-faint" style={{ left: `${mark * 100}%` }} /> : null}
    </span>
  );
}

export function ContextUse({ agent, className }: { agent: Agent; className?: string }) {
  if (!hasContext(agent)) return null;
  return (
    <span
      className={cn('inline-flex flex-none items-center gap-1.5', className)}
      data-tip={`Context: ${contextText(agent)}`}
      data-context={agent.id}
    >
      {agent.contextWindow ? <ContextBar agent={agent} className="w-10" /> : null}
      <span className="min-w-[4ch]">{contextShort(agent)}</span>
    </span>
  );
}
