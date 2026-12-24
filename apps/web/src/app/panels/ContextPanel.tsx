import type { ReactNode } from 'react';
import { useUI } from '@/store/ui';
import { useAgentGraph, useFindings, usePlan, useRunEvents, useSession } from '@/features/hooks';
import { GROUP_LABEL, agentSeconds, callsText, findingsText, groupOf, isActive, timeOf } from '@/features/agents';
import { fmtDuration } from '@/lib/format';
import { Button, Empty, Pill, SeverityTag } from '@/components/ui/primitives';
import type { Agent, EventMsg, Finding } from '@redcell/api-client';
import { Icon } from '@/components/ui/Icon';
import { eventText, isFeedEvent } from '@/lib/plan';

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

export function ContextPanel() {
  const engId = useUI((s) => s.activeSessionId);
  const runId = useUI((s) => s.activeRunId);
  const selection = useUI((s) => s.selection);
  const { data: session } = useSession(engId);
  const { data: findings } = useFindings(engId);
  const { data: graph } = useAgentGraph(runId);
  const events = useRunEvents(runId);

  if (selection?.type === 'agent' && graph) {
    const agent = graph.nodes.find((n) => n.id === selection.id);
    if (agent) {
      const recent = events.filter((e) => e.source === agent.name && isFeedEvent(e)).slice(0, 8);
      return <AgentDetail agent={agent} recent={recent} />;
    }
  }

  const finding =
    (selection?.type === 'finding' && findings?.find((f) => f.id === selection.id)) ||
    findings?.find((f) => f.severity === 'critical') ||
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
        {finding.status === 'verified' ? <Pill tone="live"><span className="inline-flex items-center gap-1"><Icon name="check" size={11} />verified</span></Pill> : <Pill>{finding.status}</Pill>}
        {finding.cwe ? <Pill>{finding.cwe}</Pill> : null}
      </div>
      <h2 className="text-sm font-bold leading-snug">{finding.title}</h2>
      <div className="font-mono text-[11px] text-muted">{finding.location}</div>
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
          <p className="text-xs text-muted">{finding.remediation}</p>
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
      <div className="flex flex-wrap gap-2 pt-1">
        <Button variant="primary">Add to report</Button>
        <Button>Open in proxy</Button>
      </div>
    </div>
  );
}

function AgentDetail({ agent, recent }: { agent: Agent; recent: EventMsg[] }) {
  const { data: plan } = usePlan(agent.objectiveId ? agent.runId : null);
  const task = plan?.find((t) => t.id === agent.objectiveId);
  const started = timeOf(agent.startedAt);
  const seconds = agentSeconds(agent, Date.now());
  const facts = [
    GROUP_LABEL[groupOf(agent.status)],
    callsText(agent),
    findingsText(agent),
    seconds === null ? '' : `${isActive(agent) ? 'running for' : 'took'} ${fmtDuration(seconds)}`,
    started === null ? '' : `started at ${new Date(started).toLocaleTimeString()}`,
  ].filter(Boolean);
  return (
    <div className="flex flex-col gap-3.5 p-3.5">
      <div className="flex items-center gap-2">
        <Pill>{agent.role}</Pill>
        <Pill tone="live">agent</Pill>
      </div>
      <h2 className="font-mono text-sm font-bold">{agent.name}</h2>
      <div>
        <Label>Status</Label>
        <p className="text-xs text-muted">
          {facts.join(', ')}
        </p>
      </div>
      {agent.objective ? (
        <div>
          <Label>Objective</Label>
          <p className="text-xs text-text">{agent.objective}</p>
          {task ? <p className="mt-1 text-[11px] text-faint">Plan task: {task.title}</p> : null}
        </div>
      ) : null}
      {agent.outcome ? (
        <div>
          <Label>Outcome</Label>
          <p className="text-xs text-muted">{agent.outcome}</p>
        </div>
      ) : null}
      <div>
        <Label>{isActive(agent) ? 'Current action' : 'Last action'}</Label>
        <Code>{agent.action || '-'}</Code>
      </div>
      <div>
        <Label>Recent activity</Label>
        {recent.length ? (
          <div className="flex flex-col gap-1">
            {recent.map((e) => (
              <div key={e.id} className="flex gap-2 font-mono text-[11px] leading-relaxed">
                <span className="text-faint">{new Date(e.ts).toLocaleTimeString()}</span>
                <span className="min-w-0 flex-1 truncate text-muted" data-tip={eventText(e)}>
                  {eventText(e)}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-[11px] text-faint">No activity streamed yet for this agent.</p>
        )}
      </div>
    </div>
  );
}
