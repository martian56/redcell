import { useEffect, useMemo, useState } from 'react';
import { useUI } from '@/store/ui';
import { useAgentGraph } from '@/features/hooks';
import { AGENT_GROUPS, countByGroup, filterAgents, isActive, splitAgents, type AgentGroup } from '@/features/agents';
import { oneOf, useUrlState } from '@/lib/urlState';
import { useIsMobile } from '@/lib/useIsMobile';
import { Empty, Spinner } from '@/components/ui/primitives';
import { AgentGraph } from './agents/AgentGraph';
import { AgentList } from './agents/AgentList';
import { AgentToolbar, type AgentView } from './agents/AgentToolbar';
import { useSelectAgent } from './agents/useSelectAgent';

const groupsCodec = {
  default: [] as AgentGroup[],
  parse: (raw: string) => {
    const wanted = raw.split(',');
    return AGENT_GROUPS.filter((g) => wanted.includes(g));
  },
  serialize: (groups: AgentGroup[]) => groups.join(','),
};

function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [ticking]);
  return now;
}

export function AgentsPanel() {
  const runId = useUI((s) => s.activeRunId);
  const { data, isLoading } = useAgentGraph(runId);
  const { selectedId, selectAgent } = useSelectAgent();
  const mobile = useIsMobile();
  const [picked, setView] = useUrlState<AgentView>('agentView', { default: 'list', parse: oneOf(['list', 'graph'] as const), history: 'replace', instant: true });
  const [groups, setGroups] = useUrlState<AgentGroup[]>('agentStatus', { ...groupsCodec, history: 'replace', instant: true });
  const [q, setQ] = useUrlState<string>('agentSearch', { default: '', history: 'replace', debounce: 250 });
  const [done, setDone] = useUrlState<string>('agentDone', { default: '', parse: oneOf(['open']), history: 'replace', instant: true });

  const nodes = useMemo(() => data?.nodes ?? [], [data]);
  const { root, executors } = useMemo(() => splitAgents(nodes), [nodes]);
  const counts = useMemo(() => countByGroup(executors), [executors]);
  const groupKey = groups.join(',');
  const filtered = groupKey !== '' || q.trim() !== '';
  const matching = useMemo(
    () => filterAgents(executors, groupKey ? (groupKey.split(',') as AgentGroup[]) : [], q),
    [executors, groupKey, q],
  );
  const matches = useMemo(() => (filtered ? new Set(matching.map((a) => a.id)) : null), [filtered, matching]);
  const now = useNow(nodes.some(isActive));

  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (nodes.length === 0) return <Empty>No active run.</Empty>;

  const view = mobile ? 'list' : picked;

  return (
    <div className="flex h-full flex-col">
      <AgentToolbar
        counts={counts}
        groups={groups}
        onGroups={setGroups}
        q={q}
        onQ={setQ}
        view={view}
        onView={setView}
        showViews={!mobile}
      />
      {view === 'graph' ? (
        <AgentGraph key={runId} agents={nodes} matches={matches} now={now} selectedId={selectedId} onSelect={selectAgent} />
      ) : (
        <AgentList
          root={root}
          agents={matching}
          filtered={filtered}
          now={now}
          doneOpen={done === 'open'}
          onDoneOpen={(open) => setDone(open ? 'open' : '')}
          selectedId={selectedId}
          onSelect={selectAgent}
        />
      )}
    </div>
  );
}
