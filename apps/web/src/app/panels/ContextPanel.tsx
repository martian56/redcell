import type { ReactNode } from 'react';
import { useUI } from '@/store/ui';
import { useAgentGraph, useFindings, useSession } from '@/features/hooks';
import { useLiveUsage } from '@/features/contextHooks';
import { isActive } from '@/features/agents';
import { useNow } from '@/lib/useNow';
import { Empty, Pill, SeverityTag } from '@/components/ui/primitives';
import type { Finding, Severity } from '@redcell/api-client';
import { Icon } from '@/components/ui/Icon';
import { findingStatusColor, findingStatusLabel } from '@/features/findingStatus';
import { AgentWatch } from './agents/AgentWatch';

const NOISE_LABELS: Record<string, string> = {
  quiet: 'Quiet',
  balanced: 'Balanced',
  aggressive: 'Aggressive',
};

const NOISE_TONES: Record<string, 'live' | undefined> = {
  quiet: undefined,
  balanced: undefined,
  aggressive: 'live',
};

const sevRank: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };

export function ContextPanel() {
  const engId = useUI((s) => s.activeSessionId);
  const runId = useUI((s) => s.activeRunId);
  const selection = useUI((s) => s.selection);
  const select = useUI((s) => s.select);
  const { data: session } = useSession(engId);
  const { data: findings } = useFindings(engId);
  const { data: graph } = useAgentGraph(runId);
  const agent = selection?.type === 'agent' ? graph?.nodes.find((n) => n.id === selection.id) : undefined;
  useLiveUsage(agent ? runId : null);
  const now = useNow(!!agent && isActive(agent));

  if (agent) {
    return (
      <AgentWatch
        key={agent.id}
        agent={agent}
        now={now}
        findings={findings ?? []}
        onFinding={(id) => select({ type: 'finding', id })}
      />
    );
  }

  const finding =
    (selection?.type === 'finding' && findings?.find((f) => f.id === selection.id)) ||
    findings
      ?.filter((f) => f.status !== 'dismissed' && f.status !== 'fixed')
      .sort((a, b) => sevRank[a.severity] - sevRank[b.severity] || b.cvss - a.cvss)[0] ||
    findings?.[0];

  if (!finding) {
    return session?.noiseProfile ? (
      <div className="flex flex-col gap-3.5 p-3.5">
        <div>
          <Label>Noise profile</Label>
          <Pill tone={NOISE_TONES[session.noiseProfile]}>{NOISE_LABELS[session.noiseProfile] ?? session.noiseProfile}</Pill>
        </div>
        <Empty>Select a finding or an agent.</Empty>
      </div>
    ) : (
      <Empty>Select a finding or an agent.</Empty>
    );
  }
  return <FindingDetail finding={finding} noiseProfile={session?.noiseProfile} />;
}

function Label({ children }: { children: ReactNode }) {
  return (
    <div className="mb-1.5 font-mono text-[10px] font-bold uppercase tracking-[0.14em] text-faint">
      {children}
    </div>
  );
}

function Code({ children }: { children: ReactNode }) {
  return (
    <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-[var(--radius)] border border-border bg-black px-3 py-2.5 font-mono text-[11.5px] leading-relaxed text-[#c9d1dc]">
      {children}
    </pre>
  );
}

function FindingDetail({ finding, noiseProfile }: { finding: Finding; noiseProfile?: string }) {
  return (
    <div className="flex flex-col gap-3.5 p-3.5">
      {noiseProfile ? (
        <div>
          <Label>Noise profile</Label>
          <Pill tone={NOISE_TONES[noiseProfile]}>{NOISE_LABELS[noiseProfile] ?? noiseProfile}</Pill>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <SeverityTag sev={finding.severity} cvss={finding.cvss} />
        {finding.status === 'verified' ? (
          <Pill tone="live">
            <span className="inline-flex items-center gap-1">
              <Icon name="check" size={11} />
              {findingStatusLabel(finding.status)}
            </span>
          </Pill>
        ) : (
          <Pill
            className={finding.status === 'dismissed' ? 'opacity-60 line-through' : undefined}
          >
            <span style={{ color: findingStatusColor(finding.status) }}>
              {findingStatusLabel(finding.status)}
            </span>
          </Pill>
        )}
        {finding.cwe ? <Pill>{finding.cwe}</Pill> : null}
      </div>
      <h2 className="text-sm font-bold leading-snug">{finding.title}</h2>
      <div className="font-mono text-[11px] text-muted">{finding.location}</div>
      {finding.description ? (
        <div>
          <Label>Description</Label>
          <p className="whitespace-pre-wrap text-xs text-muted">{finding.description}</p>
        </div>
      ) : null}
      {finding.evidenceRequest ? (
        <div>
          <Label>Evidence · request</Label>
          <Code>{finding.evidenceRequest}</Code>
        </div>
      ) : null}
      {finding.evidenceResponse ? (
        <div>
          <Label>Response</Label>
          <Code>{finding.evidenceResponse}</Code>
        </div>
      ) : null}
      {finding.remediation ? (
        <div>
          <Label>Remediation</Label>
          <p className="whitespace-pre-wrap text-xs text-muted">{finding.remediation}</p>
        </div>
      ) : null}
      {finding.retestStatus ? (
        <div>
          <Label>Retest result</Label>
          <div className="mb-1.5 flex items-center gap-2">
            {finding.retestStatus === 'reproducible' && (
              <span className="rounded bg-red-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-red-400">
                Reproducible
              </span>
            )}
            {finding.retestStatus === 'fixed' && (
              <span className="rounded bg-blue-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-blue-400">
                Fixed
              </span>
            )}
            {finding.retestStatus === 'inconclusive' && (
              <span className="rounded bg-yellow-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-yellow-400">
                Inconclusive
              </span>
            )}
            {finding.retestAt && (
              <span className="font-mono text-[10px] text-faint">
                {new Date(finding.retestAt).toLocaleString()}
              </span>
            )}
          </div>
          {finding.retestEvidence && <Code>{finding.retestEvidence}</Code>}
        </div>
      ) : null}
    </div>
  );
}
