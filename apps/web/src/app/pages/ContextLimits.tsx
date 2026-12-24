import type { Settings } from '@redcell/api-client';
import { Select } from '@/components/ui/Dropdown';
import { Switch } from '@/components/ui/Switch';
import { fmtShort } from '@/lib/format';

type Execution = Settings['execution'];

const PERCENTS = [50, 60, 70, 80, 90, 95];
const CAPS = [0, 250_000, 500_000, 1_000_000, 2_000_000, 5_000_000];

const withCurrent = (values: number[], current: number) =>
  (values.includes(current) ? values : [...values, current].sort((a, b) => a - b)).map(String);

export function ContextLimits({ value, onChange }: { value: Execution; onChange: (next: Partial<Execution>) => void }) {
  const auto = value.autoCompact ?? true;
  const percent = value.compactAtPercent ?? 80;
  const cap = value.agentTokenCap ?? 0;
  return (
    <>
      <div className="formrow">
        <div>
          <div className="ft">Compact the context automatically</div>
          <div className="fd">
            When an agent&apos;s context fills up, older messages are replaced by a summary. The objective, scope, plan,
            findings, credentials and open shells are always kept.
          </div>
        </div>
        <Switch checked={auto} onChange={(autoCompact) => onChange({ autoCompact })} label="Compact the context automatically" />
      </div>
      <div className="formrow">
        <div>
          <div className="ft">Compact at</div>
          <div className="fd">How full the context gets before it is compacted. The rest is room for the reply and tool output.</div>
        </div>
        <div className="w-28 flex-none" role="group" aria-label="Compact at">
          <Select
            value={String(percent)}
            disabled={!auto}
            options={withCurrent(PERCENTS, percent).map((v) => ({ value: v, label: `${v}%` }))}
            onChange={(v) => onChange({ compactAtPercent: Number(v) })}
          />
        </div>
      </div>
      <div className="formrow">
        <div>
          <div className="ft">Token limit for one sub-agent</div>
          <div className="fd">A sub-agent that has used this many tokens stops and reports what it found.</div>
        </div>
        <div className="w-28 flex-none" role="group" aria-label="Token limit for one sub-agent">
          <Select
            value={String(cap)}
            options={withCurrent(CAPS, cap).map((v) => ({ value: v, label: v === '0' ? 'No limit' : fmtShort(Number(v)) }))}
            onChange={(v) => onChange({ agentTokenCap: Number(v) })}
          />
        </div>
      </div>
    </>
  );
}
