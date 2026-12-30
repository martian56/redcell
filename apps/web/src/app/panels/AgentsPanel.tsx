import { useMemo } from 'react';
import { useUI } from '@/store/ui';
import { useAgentGraph, useRun } from '@/features/hooks';
import { useLiveUsage } from '@/features/contextHooks';
import { AGENT_SORTS, type AgentSort } from '@/features/usage';
import { AGENT_GROUPS, countByGroup, filterAgents, isActive, splitAgents, type AgentGroup } from '@/features/agents';
import { oneOf, useUrlState } from '@/lib/urlState';
import { useIsMobile } from '@/lib/useIsMobile';
import { useNow } from '@/lib/useNow';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { AgentGraph } from './agents/AgentGraph';
import { AgentList } from './agents/AgentList';
import { AgentToolbar, type AgentView } from './agents/AgentToolbar';
import { SpendLine } from './agents/SpendLine';
import { useSelectAgent } from './agents/useSelectAgent';

const groupsCodec = {
  default: [] as AgentGroup[],
  parse: (raw: string) => {
    const wanted = raw.split(',');
    return AGENT_GROUPS.filter((g) => wanted.includes(g));
  },
  serialize: (groups: AgentGroup[]) => groups.join(','),
};

export function AgentsPanel() {
  const runId = useUI((s) => s.activeRunId);
  const query = useAgentGraph(runId);
  const { data, isLoading } = query;
  const { data: run } = useRun(runId);
  useLiveUsage(runId);
  const { selectedId, selectAgent } = useSelectAgent();
  const mobile = useIsMobile();
  const [picked, setView] = useUrlState<AgentView>('agentView', { default: 'list', parse: oneOf(['list', 'graph'] as const), history: 'replace', instant: true });
  const [groups, setGroups] = useUrlState<AgentGroup[]>('agentStatus', { ...groupsCodec, history: 'replace', instant: true });
  const [q, setQ] = useUrlState<string>('agentSearch', { default: '', history: 'replace', debounce: 250 });
  const [sort, setSort] = useUrlState<AgentSort>('agentSort', { default: 'status', parse: oneOf(AGENT_SORTS), history: 'replace', instant: true });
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

  if (loadFailed(query)) return <LoadError what="the agents" onRetry={query.refetch} />;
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
        sort={sort}
        onSort={setSort}
      />
      <SpendLine root={root} executors={executors} run={run} />
      {view === 'graph' ? (
        <AgentGraph key={runId} agents={nodes} matches={matches} now={now} selectedId={selectedId} onSelect={selectAgent} />
      ) : (
        <AgentList
          root={root}
          agents={matching}
          filtered={filtered}
          sort={sort}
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
