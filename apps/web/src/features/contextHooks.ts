import { useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Agent, AgentGraph, EventMsg, Finding, RunContext } from '@redcell/api-client';
import { useApi } from '@/lib/api';
import { errorDetail } from '@/lib/errors';
import { trackLink } from '@/lib/liveLink';
import { parseChatCompaction, type ChatCompaction } from '@/lib/compaction';
import { toast } from '@/components/ui/toast';
import { isActive } from './agents';
import { withUsage } from './usage';

const byTime = (a: { ts: string }, b: { ts: string }) => Date.parse(a.ts) - Date.parse(b.ts);

export function useLiveUsage(runId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  useEffect(() => {
    if (!runId) return;
    return api.agents?.subscribe?.(runId, (usage) => {
      qc.setQueryData<AgentGraph>(['agents', runId], (graph) =>
        graph?.nodes.some((n) => n.id === usage.id)
          ? { ...graph, nodes: graph.nodes.map((n) => (n.id === usage.id ? withUsage(n, usage) : n)) }
          : graph,
      );
      qc.setQueryData<RunContext>(['context', runId], (context) =>
        context?.agent?.id === usage.id ? { ...context, agent: withUsage(context.agent, usage) } : context,
      );
    });
  }, [api, qc, runId]);
}

export function useRunContext(runId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  useLiveUsage(runId);
  useEffect(() => {
    if (!runId) return;
    const refresh = () => {
      void qc.invalidateQueries({ queryKey: ['context', runId] });
      return qc.invalidateQueries({ queryKey: ['compactions', runId] }, { throwOnError: true });
    };
    const link = trackLink(`context:${runId}`, refresh);
    const unsub = api.events.subscribe(
      runId,
      (e) => e.type === 'compaction' && void refresh().catch(() => undefined),
      link.report,
    );
    return () => {
      unsub();
      link.release();
    };
  }, [api, qc, runId]);
  return useQuery({
    queryKey: ['context', runId],
    queryFn: () => api.runs.context(runId as string),
    enabled: !!runId,
    refetchInterval: (q) => (q.state.data?.pending ? 1500 : 5000),
  });
}

export function useCompactions(runId: string | null, enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: ['compactions', runId],
    queryFn: () => api.runs.compactions(runId as string),
    enabled: !!runId && enabled,
  });
}

export function useCompactContext(runId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (focus?: string) => api.runs.compact(runId as string, focus),
    onSuccess: ({ status }) => {
      toast(
        status === 'next_step' ? 'The context will be compacted before the next step' : 'Compacting the context',
        'info',
      );
      return qc.invalidateQueries({ queryKey: ['context', runId] });
    },
    onError: (err) => toast(errorDetail(err) ?? 'The context could not be compacted.', 'error'),
  });
}

export function useCompactionNotes(sessionId: string | null, runId: string | null): ChatCompaction[] {
  const api = useApi();
  const [notes, setNotes] = useState<ChatCompaction[]>([]);
  useEffect(() => {
    let active = true;
    const add = (events: EventMsg[]) => {
      const parsed = events.map(parseChatCompaction).filter((n) => n !== null);
      if (!active || !parsed.length) return;
      setNotes((prev) => {
        const fresh = parsed.filter((n) => !prev.some((x) => x.id === n.id));
        return fresh.length ? [...prev, ...fresh].sort(byTime) : prev;
      });
    };
    setNotes([]);
    if (!sessionId) return;
    const load = () => api.events.sessionHistory(sessionId, { type: 'compaction', limit: 500 }).then(add);
    const link = trackLink(`compactions:${runId}`, load);
    const unsub = runId ? api.events.subscribe(runId, (e) => add([e]), link.report) : undefined;
    load().catch(() => undefined);
    return () => {
      active = false;
      unsub?.();
      link.release();
    };
  }, [api, sessionId, runId]);
  return notes;
}

export const STEPS_PAGE = 150;
export const STEPS_MAX = 1000;

export function useAgentFindings(agent: Agent, findings: Finding[]): Finding[] {
  const api = useApi();
  const sessionId = findings[0]?.sessionId ?? null;
  const { data } = useQuery({
    queryKey: ['agent-findings', sessionId, agent.id, agent.findingsCount ?? 0, findings.length],
    queryFn: () => api.findings.list(sessionId as string, { agentId: agent.id }),
    enabled: !!sessionId,
    placeholderData: keepPreviousData,
  });
  return useMemo(() => {
    const own = new Set(data?.map((f) => f.id));
    return findings.filter((f) => own.has(f.id));
  }, [data, findings]);
}

export function useAgentActivity(agent: Agent, limit: number) {
  const api = useApi();
  const qc = useQueryClient();
  const { id, runId, name } = agent;
  const active = isActive(agent);
  const [live, setLive] = useState<EventMsg[]>([]);

  useEffect(() => {
    setLive([]);
    return api.events.subscribe(runId, (e) => {
      if (e.agentId ? e.agentId !== id : e.source !== name) return;
      setLive((prev) => (prev.some((x) => x.id === e.id) ? prev : [...prev, e]));
      void qc.invalidateQueries({ queryKey: ['agent-steps', runId, id] }, { cancelRefetch: false });
    });
  }, [api, qc, runId, id, name]);

  const steps = useQuery({
    queryKey: ['agent-steps', runId, id, limit, active],
    queryFn: () => api.runs.decisions(runId, { agentId: id, newest: true, limit }),
    refetchInterval: active ? 3000 : false,
    placeholderData: keepPreviousData,
  });
  const history = useQuery({
    queryKey: ['agent-events', runId, id, limit, active],
    queryFn: () => api.events.history(runId, { agentId: id, limit }),
    placeholderData: keepPreviousData,
  });

  const { data: stored, refetch } = history;
  useEffect(() => {
    if (live.length > STEPS_PAGE) void refetch({ cancelRefetch: false });
  }, [live.length, refetch]);
  useEffect(() => {
    if (!stored?.length) return;
    const ids = new Set(stored.map((e) => e.id));
    const oldest = stored.length >= limit ? Math.min(...stored.map((e) => Date.parse(e.ts))) : -Infinity;
    setLive((prev) => {
      const left = prev.filter((e) => !ids.has(e.id) && Date.parse(e.ts) >= oldest);
      return left.length === prev.length ? prev : left;
    });
  }, [stored, limit]);

  const events = useMemo(() => {
    const seen = new Set<string>();
    return [...(stored ?? []), ...live].filter((e) => !seen.has(e.id) && seen.add(e.id));
  }, [stored, live]);

  return {
    steps: steps.data ?? [],
    events,
    loading: steps.isLoading || history.isLoading,
    more: limit < STEPS_MAX && Math.max(steps.data?.length ?? 0, stored?.length ?? 0) >= limit,
  };
}
