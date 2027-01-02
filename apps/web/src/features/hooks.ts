import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { keepPreviousData, useInfiniteQuery, useIsMutating, useMutation, useQuery, useQueryClient, type QueryClient, type UseQueryOptions } from '@tanstack/react-query';
import { forgetDraftFiles } from '@/app/panels/chat/pending';
import { LIVE_RUN_STATUSES, liveRunOf } from '@/app/useConsoleRun';
import { useApi } from '@/lib/api';
import { readyProviders, type ProviderRef } from '@/lib/customModel';
import { errorDetail } from '@/lib/errors';
import { loadFailed } from '@/components/ui/LoadError';
import { toast } from '@/components/ui/toast';
import type { ChatMessage, ChatSendOptions, CreateFindingInput, CreateKnowledgeInput, EventMsg, FindingStatus, InterceptionEvent, NotificationFeed, PluginInput, Run, Settings, UpdateFindingInput, UpdateKnowledgeInput } from '@redcell/api-client';
import { serverNow } from '@redcell/api-client';
import { trackLink } from '@/lib/liveLink';
import { useWorkspace } from '@/store/workspace';
import { parseKnowledgeUse, type KnowledgeOrigin, type KnowledgeUse } from '@/lib/knowledge';
import { STOP_RUN_KEY, announceStop, showStopped, useStoppingRuns } from './stoppingRuns';

export function useSessions() {
  const api = useApi();
  return useQuery({ queryKey: ['sessions'], queryFn: () => api.sessions.list(), refetchInterval: 10_000 });
}

export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: ['auth', 'me'], queryFn: () => api.auth.me(), staleTime: 60_000 });
}

export function useNotifications() {
  const api = useApi();
  return useQuery({
    queryKey: ['notifications'],
    queryFn: () => api.notifications.list(),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });
}

export function useNotificationList(params: { limit: number; unread?: boolean; kind?: string }) {
  const api = useApi();
  return useQuery({
    queryKey: ['notifications', 'list', params],
    queryFn: () => api.notifications.list(params),
    refetchInterval: 30_000,
    placeholderData: keepPreviousData,
  });
}

function takeFeed(qc: QueryClient, feed: NotificationFeed) {
  qc.setQueryData(['notifications'], feed);
  return qc.invalidateQueries({ queryKey: ['notifications', 'list'] });
}

export function useMarkNotificationRead() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not mark the notification as read.' },
    mutationFn: (id: string) => api.notifications.markRead(id),
    onSuccess: (feed) => takeFeed(qc, feed),
  });
}

export function useMarkAllNotificationsRead() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not mark the notifications as read.' },
    mutationFn: () => api.notifications.markAllRead(),
    onSuccess: (feed) => takeFeed(qc, feed),
  });
}

export function useSession(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['session', id],
    queryFn: () => api.sessions.get(id as string),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data?.status === 'planning' ? 3000 : false),
  });
}

export function useCreateDraftSession() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (input: Parameters<typeof api.sessions.createDraft>[0]) => api.sessions.createDraft(input),
    onSuccess: (session) => {
      qc.setQueryData(['session', session.id], session);
      void qc.invalidateQueries({ queryKey: ['sessions'] });
    },
  });
}

export function useStartSession() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (id: string) => api.sessions.start(id),
    onSuccess: ({ session, run }) => {
      qc.setQueryData(['session', session.id], session);
      qc.setQueryData(['run', run.id], run);
      void qc.invalidateQueries({ queryKey: ['session', session.id] });
      void qc.invalidateQueries({ queryKey: ['runs', session.id] });
      void qc.invalidateQueries({ queryKey: ['sessions'] });
      void qc.invalidateQueries({ queryKey: ['recent-runs'] });
    },
  });
}

export function useRuns(sessionId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['runs', sessionId],
    queryFn: () => api.runs.list(sessionId as string),
    enabled: !!sessionId,
    refetchInterval: 10_000,
  });
}

export function useRecentRuns(limit: number) {
  const api = useApi();
  return useQuery({
    queryKey: ['recent-runs', limit],
    queryFn: () => api.runs.recent(limit),
    refetchInterval: 5000,
  });
}

export const SET_ACTIVE_RUN_KEY = ['set-active-run'];

export function useSetActiveRun() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationKey: SET_ACTIVE_RUN_KEY,
    mutationFn: ({ sessionId, runId }: { sessionId: string; runId: string }) =>
      api.sessions.setActiveRun(sessionId, runId),
    onSuccess: (session, { sessionId }) => {
      qc.setQueryData(['session', sessionId], session);
      void qc.invalidateQueries({ queryKey: ['session', sessionId] });
      void qc.invalidateQueries({ queryKey: ['sessions'] });
    },
  });
}

export function useRun(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['run', id],
    queryFn: () => api.runs.get(id as string),
    enabled: !!id,
    refetchInterval: 4000,
  });
}

export function useElapsed(run: Run | undefined): number {
  const sinceMs = run?.activeSince ? new Date(run.activeSince).getTime() : 0;
  const approvalWait = run?.waitingForOperator?.kind === 'approval' ? run.waitingForOperator : null;
  const frozenAt = approvalWait?.askedAt ? new Date(approvalWait.askedAt).getTime() : Number.NaN;
  const pausedForApproval = !!approvalWait;
  const [now, setNow] = useState(serverNow);

  useEffect(() => {
    if (!sinceMs || pausedForApproval) return;
    setNow(serverNow());
    const id = setInterval(() => setNow(serverNow()), 1000);
    return () => clearInterval(id);
  }, [sinceMs, pausedForApproval]);

  if (!run) return 0;
  if (!sinceMs) return run.elapsedSec;
  const endMs = pausedForApproval && !Number.isNaN(frozenAt) ? frozenAt : now;
  return run.elapsedSec + Math.max(0, Math.floor((endMs - sinceMs) / 1000));
}

// Panels poll while open to track a live run without a per-entity websocket.
const LIVE = 2500;
const IDLE = 30_000;

function useRunPoll<T>(live: boolean | undefined, options: UseQueryOptions<T>) {
  const query = useQuery({ ...options, refetchInterval: live === false ? IDLE : LIVE });
  const qc = useQueryClient();
  const wasLive = useRef(false);
  const loading = useRef(false);
  loading.current = qc.getQueryState(options.queryKey)?.fetchStatus === 'fetching';
  const { refetch } = query;
  useEffect(() => {
    if (wasLive.current && live === false) {
      const startedWhileLive = loading.current;
      const load = refetch({ cancelRefetch: false });
      if (startedWhileLive) void load.then(() => refetch({ cancelRefetch: false }));
    }
    wasLive.current = live === true;
  }, [live, refetch]);
  return query;
}

function useSessionPoll<T>(sessionId: string | null, options: UseQueryOptions<T>) {
  const { data: runs } = useRuns(sessionId);
  return useRunPoll(runs ? !!liveRunOf(runs) : undefined, { ...options, enabled: !!sessionId });
}

export function useAgentGraph(runId: string | null) {
  const api = useApi();
  const { data: run } = useRun(runId);
  return useRunPoll(run ? LIVE_RUN_STATUSES.has(run.status) : undefined, {
    queryKey: ['agents', runId],
    queryFn: () => api.agents.graph(runId as string),
    enabled: !!runId,
  });
}

export function useFindings(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['findings', sessionId],
    queryFn: () => api.findings.list(sessionId as string),
  });
}

export function useShellList(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['shells', sessionId],
    queryFn: () => api.shells.list(sessionId as string),
  });
}

export function useOpenShell(sessionId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not open a shell.' },
    mutationFn: (label?: string) =>
      api.shells.open(sessionId as string, { kind: 'interactive', label: label || 'operator' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['shells', sessionId] }),
  });
}

export function useCloseShell(sessionId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not close the shell.' },
    mutationFn: (id: string) => api.shells.close(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['shells', sessionId] }),
  });
}

export function useListeners(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['listeners', sessionId],
    queryFn: () => api.listeners.list(sessionId as string),
  });
}

export function useProxy(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['proxy', sessionId],
    queryFn: () => api.proxy.history(sessionId as string),
  });
}

export function useEvidence(sessionId: string | null, findingId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['evidence', sessionId, findingId],
    queryFn: () => api.proxy.evidence(sessionId as string, findingId as string),
    enabled: !!sessionId && !!findingId,
  });
}

export function useBindEvidence(sessionId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not attach the request to the finding.' },
    mutationFn: ({ findingId, entryIds }: { findingId: string; entryIds: string[] }) =>
      api.proxy.bindEvidence(sessionId as string, findingId, entryIds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['evidence'] });
      qc.invalidateQueries({ queryKey: ['proxy'] });
    },
  });
}

export function useAttackSurface(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['hosts', sessionId],
    queryFn: () => api.attackSurface.hosts(sessionId as string),
  });
}

export function useLoot(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['loot', sessionId],
    queryFn: () => api.loot.list(sessionId as string),
  });
}

export function useCoverageStats(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['coverage-stats', sessionId],
    queryFn: () => api.coverage.stats(sessionId as string),
  });
}

export function useCoverageHosts(sessionId: string | null) {
  const api = useApi();
  return useSessionPoll(sessionId, {
    queryKey: ['coverage-hosts', sessionId],
    queryFn: () => api.coverage.hosts(sessionId as string),
  });
}

export function useFindingHistory(findingId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['finding-history', findingId],
    queryFn: () => api.findings.history(findingId as string),
    enabled: !!findingId,
  });
}

export function useCreateFinding() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ sessionId, input }: { sessionId: string; input: CreateFindingInput }) =>
      api.findings.create(sessionId, input),
    onSuccess: (created, vars) => {
      void qc.invalidateQueries({ queryKey: ['findings', vars.sessionId] });
      void qc.invalidateQueries({ queryKey: ['finding-history', created.id] });
      void qc.invalidateQueries({ queryKey: ['sessions'] });
      void qc.invalidateQueries({ queryKey: ['session', vars.sessionId] });
    },
  });
}

export function useUpdateFinding() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, input }: { id: string; input: UpdateFindingInput }) =>
      api.findings.update(id, input),
    onSuccess: (updated) => {
      void qc.invalidateQueries({ queryKey: ['findings', updated.sessionId] });
      void qc.invalidateQueries({ queryKey: ['finding-history', updated.id] });
      void qc.invalidateQueries({ queryKey: ['sessions'] });
      void qc.invalidateQueries({ queryKey: ['session', updated.sessionId] });
    },
  });
}

export function useSetFindingStatus() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: string; status: FindingStatus }) =>
      api.findings.setStatus(id, status),
    onSuccess: (_updated, vars) => {
      void qc.invalidateQueries({ queryKey: ['findings'] });
      void qc.invalidateQueries({ queryKey: ['finding-history', vars.id] });
    },
    onError: (err) => toast(errorDetail(err) ?? 'Could not update the finding.', 'error'),
  });
}

export function useMergeFindings() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not merge the findings.' },
    mutationFn: ({ primaryId, duplicateIds }: { primaryId: string; duplicateIds: string[] }) =>
      api.findings.merge(primaryId, duplicateIds),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['findings'] });
      void qc.invalidateQueries({ queryKey: ['finding-history'] });
    },
  });
}

export function useRetestFinding() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not start the retest.' },
    mutationFn: ({ sessionId, findingId }: { sessionId: string; findingId: string }) =>
      api.findings.retest(sessionId, findingId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['findings'] }),
  });
}

export function useRetestAllFindings() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not start the retests.' },
    mutationFn: (sessionId: string) => api.findings.retestAll(sessionId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['findings'] }),
  });
}

export function useCreateRun() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({
      sessionId,
      ...input
    }: {
      sessionId: string;
      name?: string;
      model?: string;
      provider?: string;
      instruction?: string;
    }) => api.runs.create(sessionId, input),
    onSuccess: (_run, vars) => {
      void qc.invalidateQueries({ queryKey: ['runs', vars.sessionId] });
      void qc.invalidateQueries({ queryKey: ['session', vars.sessionId] });
      void qc.invalidateQueries({ queryKey: ['sessions'] });
    },
  });
}

export function useRunControls() {
  const api = useApi();
  const qc = useQueryClient();
  const invalidate = (r: { id: string; sessionId: string }) =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['run', r.id] }),
      qc.invalidateQueries({ queryKey: ['runs', r.sessionId] }),
    ]);
  const failed = (action: string) => (err: unknown) =>
    toast(errorDetail(err) ?? `Could not ${action} the run.`, 'error');
  const pause = useMutation({ mutationFn: (id: string) => api.runs.pause(id), onSuccess: invalidate, onError: failed('pause') });
  const resume = useMutation({ mutationFn: (id: string) => api.runs.resume(id), onSuccess: invalidate, onError: failed('resume') });
  const stop = useMutation({
    mutationKey: STOP_RUN_KEY,
    mutationFn: (id: string) => api.runs.stop(id),
    onMutate: (id) => announceStop(id),
    onSuccess: async (r, _id, end) => {
      end(r);
      await showStopped(qc, r);
    },
    onError: (err, _id, end) => {
      end?.();
      failed('stop')(err);
    },
  });
  const stopping = useStoppingRuns();
  return { pause, resume, stop, stopping };
}

export function useSettings() {
  const api = useApi();
  return useQuery({ queryKey: ['settings'], queryFn: () => api.settings.get() });
}

export function useProviders() {
  const api = useApi();
  return useQuery({ queryKey: ['providers'], queryFn: () => api.settings.providers() });
}

export function useProviderKeys() {
  const api = useApi();
  return useQuery({ queryKey: ['provider-keys'], queryFn: () => api.settings.providerKeys() });
}

export function useReadyProviders(): ProviderRef[] | undefined {
  const providers = useProviders();
  const keys = useProviderKeys();
  const settings = useSettings();
  const pending = !providers.data || !keys.data || !settings.data;
  return useMemo(
    () => (pending ? undefined : readyProviders(providers.data ?? [], keys.data ?? [], settings.data?.llm)),
    [pending, providers.data, keys.data, settings.data],
  );
}

export function useAvailableModels() {
  const api = useApi();
  return useQuery({ queryKey: ['available-models'], queryFn: () => api.settings.availableModels() });
}

export function useModelCatalog() {
  const api = useApi();
  return useQuery({ queryKey: ['model-catalog'], queryFn: () => api.settings.modelCatalog(), staleTime: 300_000 });
}

export function useModelFacts(provider: string | null | undefined, model: string | null | undefined) {
  const { data } = useModelCatalog();
  if (!model || !data) return undefined;
  return data.find((m) => m.model === model && (!provider || m.provider === provider)) ?? null;
}

export function useHelpers(runId?: string | null, opts?: { enabled?: boolean }) {
  const api = useApi();
  return useQuery({
    queryKey: ['helpers', runId ?? null],
    queryFn: () => api.settings.helpers(runId ? { runId } : undefined),
    staleTime: 30_000,
    enabled: opts?.enabled ?? true,
  });
}

export function useEmbeddings() {
  const api = useApi();
  return useQuery({ queryKey: ['embeddings'], queryFn: () => api.settings.embeddings(), staleTime: 30_000 });
}

export function useSetProviderKey() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (input: Parameters<typeof api.settings.setProviderKey>[0]) =>
      api.settings.setProviderKey(input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['provider-keys'] });
      qc.invalidateQueries({ queryKey: ['helpers'] });
      qc.invalidateQueries({ queryKey: ['embeddings'] });
      qc.invalidateQueries({ queryKey: ['available-models'] });
    },
  });
}

export function useRemoveProviderKey() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (providerId: string) => api.settings.removeProviderKey(providerId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['provider-keys'] });
      qc.invalidateQueries({ queryKey: ['helpers'] });
      qc.invalidateQueries({ queryKey: ['embeddings'] });
      qc.invalidateQueries({ queryKey: ['available-models'] });
    },
  });
}

export function useNgrokStatus() {
  const api = useApi();
  return useQuery({ queryKey: ['ngrok'], queryFn: () => api.settings.ngrokStatus() });
}

export function useSetNgrokToken() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (token: string) => api.settings.setNgrokToken(token),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['ngrok'] }),
  });
}

export function useClearNgrokToken() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: () => api.settings.clearNgrokToken(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['ngrok'] }),
  });
}

export function useCapabilities() {
  const api = useApi();
  return useQuery({ queryKey: ['capabilities'], queryFn: () => api.system.capabilities() });
}

export function useSetupStatus() {
  const api = useApi();
  return useQuery({ queryKey: ['setup-status'], queryFn: () => api.settings.setupStatus() });
}

export function useDismissSetupAction() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not dismiss that.' },
    mutationFn: (action: string) => api.settings.dismissSetupAction(action),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['setup-status'] }),
  });
}

export function useSaveSettings() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (next: Settings) => api.settings.save(next),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['settings'] });
      qc.invalidateQueries({ queryKey: ['helpers'] });
      qc.invalidateQueries({ queryKey: ['embeddings'] });
    },
  });
}

export function useServers() {
  const api = useApi();
  return useQuery({ queryKey: ['servers'], queryFn: () => api.servers.list() });
}

export function useServer(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['server', id],
    queryFn: () => api.servers.get(id as string),
    enabled: !!id,
  });
}

export function useCreateServer() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (input: Parameters<typeof api.servers.create>[0]) => api.servers.create(input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['servers'] }),
  });
}

export function useUpdateServer() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, input }: { id: string; input: Parameters<typeof api.servers.update>[1] }) =>
      api.servers.update(id, input),
    onSuccess: (_r, { id }) => {
      qc.invalidateQueries({ queryKey: ['servers'] });
      qc.invalidateQueries({ queryKey: ['server', id] });
    },
  });
}

export function useTestServer() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not test the server.' },
    mutationFn: (id: string) => api.servers.test(id),
    onSuccess: (_r, id) => {
      qc.invalidateQueries({ queryKey: ['servers'] });
      qc.invalidateQueries({ queryKey: ['server', id] });
    },
  });
}

export function useRemoveServer() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not remove the server.' },
    mutationFn: (id: string) => api.servers.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['servers'] }),
  });
}

export function useProxies() {
  const api = useApi();
  return useQuery({ queryKey: ['proxies'], queryFn: () => api.proxies.list() });
}

export function useProxyById(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['proxy-item', id],
    queryFn: () => api.proxies.get(id as string),
    enabled: !!id,
  });
}

export function useCreateProxy() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (input: Parameters<typeof api.proxies.create>[0]) => api.proxies.create(input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['proxies'] }),
  });
}

export function useUpdateProxy() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, input }: { id: string; input: Parameters<typeof api.proxies.update>[1] }) =>
      api.proxies.update(id, input),
    onSuccess: (_r, { id }) => {
      qc.invalidateQueries({ queryKey: ['proxies'] });
      qc.invalidateQueries({ queryKey: ['proxy-item', id] });
    },
  });
}

export function useTestProxy() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not test the proxy.' },
    mutationFn: (id: string) => api.proxies.test(id),
    onSuccess: (_r, id) => {
      qc.invalidateQueries({ queryKey: ['proxies'] });
      qc.invalidateQueries({ queryKey: ['proxy-item', id] });
    },
  });
}

export function useRemoveProxy() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not remove the proxy.' },
    mutationFn: (id: string) => api.proxies.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['proxies'] }),
  });
}

export function useVpnProfiles(refetchInterval?: number) {
  const api = useApi();
  return useQuery({ queryKey: ['vpn-profiles'], queryFn: () => api.vpn.list(), refetchInterval });
}

export function useVpnProfile(id: string | null, refetchInterval?: number) {
  const api = useApi();
  return useQuery({
    queryKey: ['vpn-profile', id],
    queryFn: () => api.vpn.get(id as string),
    enabled: !!id,
    refetchInterval,
  });
}

export function useCreateVpnProfile() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (input: Parameters<typeof api.vpn.create>[0]) => api.vpn.create(input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['vpn-profiles'] }),
  });
}

export function useUpdateVpnProfile() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, input }: { id: string; input: Parameters<typeof api.vpn.update>[1] }) =>
      api.vpn.update(id, input),
    onSuccess: (_r, { id }) => {
      void qc.invalidateQueries({ queryKey: ['vpn-profiles'] });
      void qc.invalidateQueries({ queryKey: ['vpn-profile', id] });
    },
  });
}

export function useTestVpnProfile() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, serverId }: { id: string; serverId?: string }) => api.vpn.test(id, serverId),
    onSuccess: (_r, { id }) => {
      void qc.invalidateQueries({ queryKey: ['vpn-profiles'] });
      void qc.invalidateQueries({ queryKey: ['vpn-profile', id] });
    },
  });
}

export function useRemoveVpnProfile() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (id: string) => api.vpn.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['vpn-profiles'] }),
  });
}

export function useSessionVpnWatch(id: string | null, live: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ['session', id],
    queryFn: () => api.sessions.get(id as string),
    enabled: !!id,
    refetchInterval: (query) => {
      const state = query.state.data?.vpnState;
      return live || state?.kept || state?.status === 'connecting' || state?.status === 'reconnecting'
        ? 5_000
        : 20_000;
    },
  });
}

export function useDisconnectVpn() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (sessionId: string) => api.vpn.disconnect(sessionId),
    onSuccess: (session, sessionId) => {
      qc.setQueryData(['session', sessionId], session);
      void qc.invalidateQueries({ queryKey: ['session', sessionId] });
    },
  });
}

export function useReconnectVpn() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (sessionId: string) => api.vpn.reconnect(sessionId),
    onSuccess: (session, sessionId) => {
      qc.setQueryData(['session', sessionId], session);
    },
  });
}

export function useReports(sessionId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['reports', sessionId],
    queryFn: () => api.reports.list(sessionId as string),
    enabled: !!sessionId,
    // Poll until a generating report flips to ready.
    refetchInterval: (q) =>
      (q.state.data ?? []).some((r) => r.status === 'generating') ? 2000 : false,
  });
}

export function useCreateReport(sessionId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not generate the report.' },
    mutationFn: (input: Parameters<typeof api.reports.create>[1]) =>
      api.reports.create(sessionId as string, input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['reports', sessionId] }),
  });
}

export function useDeleteReport() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not delete the report.' },
    mutationFn: (id: string) => api.reports.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['reports'] }),
  });
}

function sameAttachments(a: ChatMessage, b: ChatMessage): boolean {
  return JSON.stringify(a.attachments ?? null) === JSON.stringify(b.attachments ?? null);
}

export function mergeChat(prev: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
  const byId = new Map(prev.map((m) => [m.id, m]));
  const updates = new Map(
    incoming.filter((m) => byId.has(m.id) && !sameAttachments(byId.get(m.id)!, m)).map((m) => [m.id, m]),
  );
  const base = updates.size ? prev.map((m) => updates.get(m.id) ?? m) : prev;
  const fresh = incoming.filter((m) => !byId.has(m.id));
  if (!fresh.length) return base;
  return [...base, ...fresh]
    .map((m, i) => {
      const t = Date.parse(m.ts);
      return { m, i, t: Number.isNaN(t) ? Number.POSITIVE_INFINITY : t };
    })
    .sort((a, b) => a.t - b.t || a.i - b.i)
    .map((x) => x.m);
}

function useHistoryRetry() {
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const waiting = useRef<(() => void) | null>(null);
  const loads = useRef(0);
  const settle = useCallback((worked: boolean, since = loads.current) => {
    if (worked) loads.current += 1;
    else if (since !== loads.current) return;
    setFailed(!worked);
    waiting.current?.();
    waiting.current = null;
  }, []);
  const retry = useCallback(
    () =>
      new Promise<void>((done) => {
        waiting.current = done;
        setAttempt((n) => n + 1);
      }),
    [],
  );
  return { failed, setFailed, attempt, retry, settle, loads };
}

function isSpokenReply(m: ChatMessage): boolean {
  return m.role === 'assistant' && (!m.card || m.card.type === 'retry' || m.card.type === 'stopped') && !!m.text.trim();
}

export function useSessionChat(sessionId: string | null, runId: string | null) {
  const api = useApi();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [liveReply, setLiveReply] = useState<ChatMessage | null>(null);
  const { failed, setFailed, attempt, retry, settle, loads } = useHistoryRetry();
  const shownSession = useRef(sessionId);
  shownSession.current = sessionId;
  const behind = useRef<string | null>(null);

  useEffect(() => {
    setMessages([]);
    setLiveReply(null);
    setLoaded(false);
    setFailed(false);
  }, [api, sessionId, setFailed]);

  useEffect(() => {
    let active = true;
    if (!sessionId) return;
    const since = loads.current;
    api.chat
      .sessionHistory(sessionId)
      .then((h) => {
        if (!active) return;
        setMessages((live) => mergeChat(h, live));
        setLoaded(true);
        settle(true);
      })
      .catch(() => {
        if (active) settle(false, since);
      });
    return () => {
      active = false;
    };
  }, [api, sessionId, attempt, settle, loads]);

  useEffect(() => {
    if (!runId) return;
    let active = true;
    const recover = async () => {
      const session = shownSession.current;
      const h = await (session ? api.chat.sessionHistory(session) : api.chat.history(runId));
      if (!active || shownSession.current !== session) return;
      setMessages((prev) => mergeChat(prev, h));
      if (session) {
        setLoaded(true);
        settle(true);
      }
    };
    const link = trackLink(`chat:${runId}`, recover);
    const unsub = api.chat.subscribe(
      runId,
      (m) => {
        if (!active) return;
        setMessages((prev) => mergeChat(prev, [m]));
        if (isSpokenReply(m)) setLiveReply(m);
      },
      link.report,
    );
    const own = shownSession.current;
    if (own && behind.current === own) link.catchUp();
    behind.current = null;
    api.chat
      .history(runId)
      .then((h) => {
        if (active) setMessages((prev) => mergeChat(prev, h));
      })
      .catch(() => undefined);
    return () => {
      active = false;
      unsub();
      if (link.release()) behind.current = own;
    };
  }, [api, runId, settle]);

  const send = async (text: string, opts?: ChatSendOptions) => {
    if (!runId || (!text.trim() && !opts?.attachments?.length && !opts?.playbooks?.length)) return;
    const msg = await api.chat.send(runId, text.trim(), opts);
    if (!msg.queued && shownSession.current === sessionId) setMessages((prev) => mergeChat(prev, [msg]));
    return msg;
  };

  return { messages, liveReply, send, loaded, failed, retry };
}

const QUEUE_POLL_MS = 3000;
const NOTHING_QUEUED: ChatMessage[] = [];

export function useChatQueue(runId: string | null, messages: ChatMessage[]) {
  const api = useApi();
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ['chatQueue', runId],
    queryFn: () => api.chat.queue(runId as string),
    enabled: !!runId,
    refetchInterval: QUEUE_POLL_MS,
  });
  const { data, refetch: retry } = query;
  const queued = useMemo(() => {
    if (!data?.length) return NOTHING_QUEUED;
    const delivered = new Set(messages.map((m) => m.id));
    return data.filter((m) => !delivered.has(m.id));
  }, [data, messages]);
  const add = useCallback(
    (msg: ChatMessage) => {
      const key = ['chatQueue', msg.runId];
      void qc.cancelQueries({ queryKey: key });
      qc.setQueryData<ChatMessage[]>(key, (prev = []) =>
        prev.some((m) => m.id === msg.id) ? prev : [...prev, msg],
      );
    },
    [qc],
  );
  const remove = useMutation({
    meta: { failure: 'Could not remove the message from the queue.' },
    mutationFn: (msg: ChatMessage) => api.chat.unqueue(msg.runId, msg.id),
    onSuccess: (_, msg) =>
      qc.setQueryData<ChatMessage[]>(['chatQueue', msg.runId], (prev) => prev?.filter((m) => m.id !== msg.id)),
    onSettled: (_, __, msg) => qc.invalidateQueries({ queryKey: ['chatQueue', msg.runId] }),
  });
  const sendNow = useMutation({
    meta: { failure: 'Could not send the queued message now.' },
    mutationFn: (msg: ChatMessage) => api.chat.sendQueued(msg.runId, msg.id),
    onSuccess: (_, msg) =>
      qc.setQueryData<ChatMessage[]>(['chatQueue', msg.runId], (prev) =>
        prev?.some((m) => m.id === msg.id) ? [msg, ...prev.filter((m) => m.id !== msg.id)] : prev,
      ),
    onSettled: (_, __, msg) => qc.invalidateQueries({ queryKey: ['chatQueue', msg.runId] }),
  });
  return { queued, failed: loadFailed(query), retry, add, remove, sendNow };
}

const REPLY_POLL_MS = 1000;
export const REPLY_WAIT_MS = 10 * 60_000;

export function useReplyInProgress(runId: string | null, expecting: boolean, last?: ChatMessage): string | null {
  const api = useApi();
  const lastMessageId = last?.id;
  const unanswered = () =>
    last?.role === 'operator' && last.runId === runId && Date.now() - Date.parse(last.ts) < REPLY_WAIT_MS;
  const { data, refetch } = useQuery({
    queryKey: ['replyInProgress', runId],
    queryFn: () => api.chat.replyInProgress(runId as string),
    enabled: !!runId,
    refetchInterval: (q) => (expecting || unanswered() || q.state.data?.messageId ? REPLY_POLL_MS : false),
  });
  useEffect(() => {
    if (runId && lastMessageId) void refetch();
  }, [runId, lastMessageId, refetch]);
  return (runId && data?.messageId) || null;
}

export function useStopReply(runId: string | null) {
  const api = useApi();
  return useMutation({
    meta: { failure: 'Could not stop the reply.' },
    mutationFn: (messageId?: string) => api.chat.stopReply(runId as string, messageId),
  });
}

const eventTime = (e: EventMsg) => {
  const t = Date.parse(e.ts);
  return Number.isNaN(t) ? Number.MAX_VALUE : t;
};

interface EventLogState {
  events: EventMsg[];
  hasMore: boolean;
}

const EMPTY_LOG: EventLogState = { events: [], hasMore: false };

function mergeEvents(live: EventMsg[], history: EventMsg[], cap?: number): { events: EventMsg[]; cut: boolean } {
  const seen = new Set(live.map((e) => e.id));
  const merged = [...live, ...history.filter((e) => !seen.has(e.id))]
    .sort((a, b) => eventTime(b) - eventTime(a));
  if (cap === undefined || merged.length <= cap) return { events: merged, cut: false };
  return { events: merged.slice(0, cap), cut: true };
}

function leavesGap(shown: EventMsg[], page: EventMsg[], max: number): boolean {
  const oldest = shown[shown.length - 1];
  const last = page[page.length - 1];
  if (!oldest || !last || page.length < max) return false;
  return eventTime(last) > eventTime(oldest) && !shown.some((e) => e.id === last.id);
}

/** Run event stream, newest first. Loads durable history on mount, merges live events, and pages older ones. */
export function useRunEventLog(runId: string | null, max = 60) {
  const api = useApi();
  const [state, setState] = useState<EventLogState>(EMPTY_LOG);
  const logRef = useRef<EventLogState>(EMPTY_LOG);
  const setLog = useCallback((next: EventLogState) => {
    logRef.current = next;
    setState(next);
  }, []);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreFailed, setLoadMoreFailed] = useState(false);
  const { failed, setFailed, attempt, retry, settle, loads } = useHistoryRetry();
  const expandedRef = useRef(false);
  const loadingMoreRef = useRef(false);
  const beforeDropRef = useRef<EventMsg[] | null>(null);
  const dropsRef = useRef(0);
  const lateRef = useRef<EventMsg[]>([]);
  const genRef = useRef(0);
  const pageRef = useRef(0);

  useEffect(() => {
    expandedRef.current = false;
    loadingMoreRef.current = false;
    beforeDropRef.current = null;
    lateRef.current = [];
    setLog(EMPTY_LOG);
    setLoadingMore(false);
    setLoadMoreFailed(false);
    setFailed(false);
    return () => {
      genRef.current += 1;
    };
  }, [api, runId, max, setFailed, setLog]);

  useEffect(() => {
    let active = true;
    if (!runId) return;
    let requested = 0;
    let applied = 0;
    const load = () => {
      const request = (requested += 1);
      const drops = dropsRef.current;
      return api.events.history(runId, { limit: max }).then((h) => {
        if (!active || request < applied) return;
        applied = request;
        const { events: shown, hasMore } = logRef.current;
        const restart = leavesGap(beforeDropRef.current ?? shown, h, max);
        if (restart) {
          pageRef.current += 1;
          expandedRef.current = false;
          loadingMoreRef.current = false;
          lateRef.current = [];
          setLoadingMore(false);
        }
        const { events, cut } = mergeEvents(shown, h, expandedRef.current || loadingMoreRef.current ? undefined : max);
        setLog({ events, hasMore: restart || (expandedRef.current ? hasMore : h.length >= max || cut) });
        beforeDropRef.current = drops === dropsRef.current ? null : events;
        settle(true);
      });
    };
    const link = trackLink(`events:${runId}`, load);
    // Subscribe first so no live event is lost while history loads.
    const unsub = api.events.subscribe(
      runId,
      (e) => {
        const { events: shown, hasMore } = logRef.current;
        if (shown.some((x) => x.id === e.id)) return;
        const growing = expandedRef.current || loadingMoreRef.current;
        const oldest = shown[shown.length - 1];
        if (growing && hasMore && oldest && eventTime(e) < eventTime(oldest)) {
          if (loadingMoreRef.current) lateRef.current.push(e);
          return;
        }
        const { events, cut } = mergeEvents([e], shown, growing ? undefined : max);
        setLog({ events, hasMore: hasMore || cut });
      },
      (up) => {
        if (!up) {
          dropsRef.current += 1;
          beforeDropRef.current ??= logRef.current.events;
        }
        link.report(up);
      },
    );
    const since = loads.current;
    load().catch(() => {
      if (active) settle(false, since);
    });
    return () => {
      active = false;
      unsub();
      link.release();
    };
  }, [api, runId, max, attempt, settle, loads, setLog]);

  const loadMore = useCallback(async () => {
    if (!runId || loadingMoreRef.current || !logRef.current.hasMore) return;
    const gen = genRef.current;
    const page = (pageRef.current += 1);
    const stale = () => gen !== genRef.current || page !== pageRef.current;
    const offset = logRef.current.events.length;
    lateRef.current = [];
    loadingMoreRef.current = true;
    setLoadingMore(true);
    setLoadMoreFailed(false);
    try {
      const older = await api.events.history(runId, { limit: max, offset });
      if (stale() || leavesGap(logRef.current.events, older, max)) return;
      if (older.length > 0) expandedRef.current = true;
      const { events } = mergeEvents(logRef.current.events, older);
      const hasMore = older.length >= max;
      const oldest = events[events.length - 1];
      const late = lateRef.current.filter((e) => !hasMore || !oldest || eventTime(e) >= eventTime(oldest));
      setLog({ events: mergeEvents(events, late).events, hasMore });
    } catch {
      if (stale()) return;
      setLoadMoreFailed(true);
    } finally {
      if (!stale()) {
        loadingMoreRef.current = false;
        lateRef.current = [];
        setLoadingMore(false);
      }
    }
  }, [api, runId, max, setLog]);

  return {
    events: state.events,
    failed,
    retry,
    hasMore: state.hasMore,
    loadingMore,
    loadMoreFailed,
    loadMore,
  };
}

export function useRunEvents(runId: string | null, max = 60): EventMsg[] {
  return useRunEventLog(runId, max).events;
}

const byTime = (a: KnowledgeUse, b: KnowledgeUse) => Date.parse(a.ts) - Date.parse(b.ts);

/** Which knowledge entries the runs of a session used, oldest first, with the live run's as they happen. */
export function useKnowledgeUses(sessionId: string | null, runId: string | null) {
  const api = useApi();
  const [uses, setUses] = useState<KnowledgeUse[]>([]);

  useEffect(() => {
    let active = true;
    const add = (events: EventMsg[]) => {
      const parsed = events.map(parseKnowledgeUse).filter((u) => u !== null);
      if (!active || !parsed.length) return;
      setUses((prev) => {
        const fresh = parsed.filter((u) => !prev.some((x) => x.id === u.id));
        return fresh.length ? [...prev, ...fresh].sort(byTime) : prev;
      });
    };
    setUses([]);
    if (!sessionId) return;
    const load = () => api.events.sessionHistory(sessionId, { type: 'knowledge' }).then(add);
    const link = trackLink(`knowledge:${runId}`, load);
    const unsub = runId ? api.events.subscribe(runId, (e) => add([e]), link.report) : undefined;
    load().catch(() => undefined);
    return () => {
      active = false;
      unsub?.();
      link.release();
    };
  }, [api, sessionId, runId]);

  return uses;
}

export function usePlan(runId: string | null) {
  const api = useApi();
  const qc = useQueryClient();
  const { data: run } = useRun(runId);
  const live = run?.status === 'running' || run?.status === 'paused' || run?.status === 'queued';

  useEffect(() => {
    if (!runId) return;
    const queryKey = ['plan', runId];
    const link = trackLink(`plan:${runId}`, () => qc.invalidateQueries({ queryKey }, { throwOnError: true }));
    const unsub = api.events.subscribe(
      runId,
      (e) => e.type === 'plan' && void qc.invalidateQueries({ queryKey }),
      link.report,
    );
    return () => {
      unsub();
      link.release();
    };
  }, [api, qc, runId]);

  return useQuery({
    queryKey: ['plan', runId],
    queryFn: () => api.runs.plan(runId as string),
    enabled: !!runId,
    refetchInterval: live ? 15_000 : false,
  });
}

export function useLiveUpdatesHealth() {
  const api = useApi();
  return useQuery({
    queryKey: ['system', 'health'],
    queryFn: () => api.system.health(),
    enabled: typeof api.system?.health === 'function',
    refetchInterval: (q) => (q.state.data?.checks.redis === 'down' ? 3_000 : 10_000),
    refetchOnWindowFocus: true,
    retry: false,
  });
}

export function useVersion() {
  const api = useApi();
  return useQuery({
    queryKey: ['system', 'version'],
    queryFn: () => api.system.version(),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

export function useSelfUpdate() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: () => api.system.update(),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['system', 'update'] });
    },
  });
}

export function useReleases() {
  const api = useApi();
  return useQuery({
    queryKey: ['system', 'releases'],
    queryFn: () => api.system.releases(),
    staleTime: 60_000,
  });
}

export function useCheckReleases() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: () => api.system.checkReleases(),
    onSuccess: (data) => {
      qc.setQueryData(['system', 'releases'], data);
      void qc.invalidateQueries({ queryKey: ['system', 'version'] });
      void qc.invalidateQueries({ queryKey: ['system', 'update', 'checks'] });
      void qc.invalidateQueries({ queryKey: ['system', 'kali'] });
      void qc.invalidateQueries({ queryKey: ['system', 'mobile'] });
      void qc.invalidateQueries({ queryKey: ['notifications'] });
    },
  });
}

export function useUpdateChecks() {
  const api = useApi();
  return useQuery({ queryKey: ['system', 'update', 'checks'], queryFn: () => api.system.updateChecks() });
}

export function useUpdateStatus(follow: boolean) {
  const api = useApi();
  return useQuery({
    queryKey: ['system', 'update', 'status'],
    queryFn: () => api.system.updateStatus(),
    refetchInterval: (q) =>
      follow || q.state.data?.update?.status === 'running' ? 2_000 : q.state.status === 'error' ? 5_000 : false,
    retry: false,
  });
}

export function useUpdateHistory() {
  const api = useApi();
  return useQuery({ queryKey: ['system', 'update', 'history'], queryFn: () => api.system.updateHistory() });
}

export function useKaliInfo() {
  const api = useApi();
  return useQuery({ queryKey: ['system', 'kali'], queryFn: () => api.system.kali() });
}

export function useMobileInfo() {
  const api = useApi();
  return useQuery({ queryKey: ['system', 'mobile'], queryFn: () => api.system.mobile() });
}

export function useFiles(sessionId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['files', sessionId],
    queryFn: () => api.files.list(sessionId as string),
    enabled: !!sessionId,
  });
}

export function useFindingFiles(sessionId: string | null, findingId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['findingFiles', sessionId, findingId],
    queryFn: () => api.files.forFinding(sessionId as string, findingId as string),
    enabled: !!sessionId && !!findingId,
  });
}

export function useUploadFile(sessionId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ file, kind }: { file: File; kind?: string }) => api.files.upload(sessionId, file, kind),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['files', sessionId] }),
  });
}

export function useDeleteFile(sessionId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not delete the file.' },
    mutationFn: (fileId: string) => api.files.remove(fileId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['files', sessionId] }),
  });
}

export function useIntel(sessionId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['intel', sessionId],
    queryFn: () => api.intel.get(sessionId as string),
    enabled: !!sessionId,
  });
}

export function useUpdateSession() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, input }: { id: string; input: Parameters<typeof api.sessions.update>[1] }) =>
      api.sessions.update(id, input),
    onSuccess: (session, { id }) => {
      qc.setQueryData(['session', id], session);
      void qc.invalidateQueries({ queryKey: ['sessions'] });
      void qc.invalidateQueries({ queryKey: ['session', id] });
    },
  });
}

export function useDeleteSession() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not delete the session.' },
    mutationFn: (id: string) => api.sessions.remove(id),
    onSuccess: (_result, id) => {
      useWorkspace.getState().forgetSession(id);
      forgetDraftFiles(id);
      return qc.invalidateQueries({ queryKey: ['sessions'] });
    },
  });
}

export function useInterceptionRules(sessionId: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['interception-rules', sessionId],
    queryFn: () => api.interceptions.listRules(sessionId as string),
    enabled: !!sessionId,
  });
}

export function useCreateInterceptionRule() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ sessionId, input }: { sessionId: string; input: Parameters<typeof api.interceptions.createRule>[1] }) =>
      api.interceptions.createRule(sessionId, input),
    onSuccess: (_r, { sessionId }) => qc.invalidateQueries({ queryKey: ['interception-rules', sessionId] }),
    onError: (err) => toast(errorDetail(err) ?? 'The rule could not be saved.', 'error'),
  });
}

export function useDeleteInterceptionRule() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { failure: 'Could not delete the rule.' },
    mutationFn: ({ sessionId, ruleId }: { sessionId: string; ruleId: string }) =>
      api.interceptions.deleteRule(sessionId, ruleId),
    onSuccess: (_r, { sessionId }) => qc.invalidateQueries({ queryKey: ['interception-rules', sessionId] }),
  });
}

export function useInterceptionEvents(sessionId: string | null, status?: string) {
  const api = useApi();
  const available = typeof api?.interceptions?.listEvents === 'function';
  return useQuery({
    queryKey: ['interception-events', sessionId, status],
    queryFn: () => api.interceptions.listEvents(sessionId as string, status ? { status } : undefined),
    enabled: !!sessionId && available,
    refetchInterval: 2500,
  });
}

export function usePendingApprovalCount(sessionId: string | null): number {
  const { data } = useInterceptionEvents(sessionId, 'pending');
  return data?.length ?? 0;
}

export function useDecideInterceptionEvent(sessionId: string, eventId: string) {
  const api = useApi();
  const qc = useQueryClient();
  const mutationKey = ['decide-interception', sessionId, eventId];
  const decide = useMutation({
    mutationKey,
    mutationFn: (input: Parameters<typeof api.interceptions.decideEvent>[2]) =>
      api.interceptions.decideEvent(sessionId, eventId, input),
    onSuccess: async (decided, input) => {
      const pending = ['interception-events', sessionId, 'pending'];
      await qc.cancelQueries({ queryKey: pending });
      qc.setQueryData<InterceptionEvent[]>(pending, (events) =>
        events?.filter((e) => {
          if (e.id === eventId) return false;
          if (
            input.approveToolForRun &&
            input.status === 'approved' &&
            decided &&
            e.runId === decided.runId &&
            e.toolName === decided.toolName
          ) {
            return false;
          }
          return true;
        }),
      );
      void qc.invalidateQueries({ queryKey: ['interception-events', sessionId] });
      void qc.invalidateQueries({ queryKey: ['run'] });
      void qc.invalidateQueries({ queryKey: ['runs', sessionId] });
      void qc.invalidateQueries({ queryKey: ['recent-runs'] });
      void qc.invalidateQueries({ queryKey: ['session', sessionId] });
      void qc.invalidateQueries({ queryKey: ['sessions'] });
    },
    onError: (err) => toast(errorDetail(err) ?? 'The decision could not be sent.', 'error'),
  });
  return { decide, isDeciding: useIsMutating({ mutationKey }) > 0 };
}

export function useEngagementMemories(sessionId?: string) {
  const api = useApi();
  return useQuery({
    queryKey: ['memory', 'engagements', sessionId],
    queryFn: () => api.memory.engagements(sessionId ? { sessionId } : undefined),
  });
}

const MEMORY_PAGE = 50;

function nextOffset(last: unknown[], pages: unknown[][]): number | undefined {
  return last.length < MEMORY_PAGE ? undefined : pages.reduce((sum, page) => sum + page.length, 0);
}

function uniqueRows<T extends { id: string }>({ pages }: { pages: T[][] }): T[] {
  return [...new Map(pages.flat().map((row) => [row.id, row])).values()];
}

export function useEngagementHistory() {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: ['memory', 'engagements', 'pages'],
    queryFn: ({ pageParam }) => api.memory.engagements({ limit: MEMORY_PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
    select: uniqueRows,
  });
}

export function useEngagementCount() {
  const api = useApi();
  return useQuery({ queryKey: ['memory', 'engagements', 'count'], queryFn: () => api.memory.engagementCount() });
}

export function useKnowledge(origin?: KnowledgeOrigin) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: ['memory', 'knowledge', 'list', origin],
    queryFn: ({ pageParam }) => api.memory.knowledge({ origin, limit: MEMORY_PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: nextOffset,
    select: uniqueRows,
  });
}

export function useKnowledgeCount(origin?: KnowledgeOrigin) {
  const api = useApi();
  return useQuery({
    queryKey: ['memory', 'knowledge', 'count', origin],
    queryFn: () => api.memory.knowledgeCount({ origin }),
  });
}

export function useEmbeddingIndex() {
  const api = useApi();
  return useQuery({
    queryKey: ['memory', 'index'],
    queryFn: () => api.memory.index(),
    refetchInterval: ({ state: { data } }) => (data?.available && data.indexed < data.total ? 3_000 : 60_000),
  });
}

export function useKnowledgeEntry(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['memory', 'knowledge', 'entry', id],
    queryFn: () => api.memory.knowledgeEntry(id as string),
    enabled: !!id,
    retry: false,
  });
}

export function useCreateKnowledge() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (input: CreateKnowledgeInput) => api.memory.createKnowledge(input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['memory', 'knowledge'] }),
  });
}

export function useUpdateKnowledge() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, input }: { id: string; input: UpdateKnowledgeInput }) =>
      api.memory.updateKnowledge(id, input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['memory', 'knowledge'] }),
  });
}

export function useDeleteKnowledge() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    meta: { handled: true },
    mutationFn: (id: string) => api.memory.deleteKnowledge(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['memory', 'knowledge'] });
    },
  });
}

export function useMemorySearch() {
  const api = useApi();
  return useMutation({
    meta: { handled: true },
    mutationFn: (query: string) => api.memory.search({ query }),
  });
}

export function useSkills() {
  const api = useApi();
  return useQuery({ queryKey: ['skills'], queryFn: () => api.skills.list() });
}

export function useSkill(name: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['skill', name?.toLowerCase()],
    queryFn: () => api.skills.get(name as string),
    enabled: !!name,
  });
}

function useInvalidateSkills() {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: ['skills'] }),
      qc.invalidateQueries({ queryKey: ['skill'] }),
    ]);
}

export function useSaveSkill() {
  const api = useApi();
  const invalidate = useInvalidateSkills();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ name, body }: { name: string; body: string }) => api.skills.save(name, body),
    onSuccess: invalidate,
  });
}

export function useSetSkillEnabled() {
  const api = useApi();
  const invalidate = useInvalidateSkills();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ name, enabled }: { name: string; enabled: boolean }) => api.skills.setEnabled(name, enabled),
    onSuccess: invalidate,
  });
}

export function useRemoveSkill() {
  const api = useApi();
  const invalidate = useInvalidatePlugins();
  return useMutation({
    meta: { handled: true },
    mutationFn: (name: string) => api.skills.remove(name),
    onSuccess: invalidate,
  });
}

export function usePlugins() {
  const api = useApi();
  return useQuery({ queryKey: ['plugins'], queryFn: () => api.plugins.list() });
}

const fileIds = new WeakMap<File, number>();
let nextFileId = 1;

function fileId(file: File): number {
  const id = fileIds.get(file) ?? nextFileId++;
  fileIds.set(file, id);
  return id;
}

export function usePluginPreview(input: PluginInput | null) {
  const api = useApi();
  const key = !input ? null : 'file' in input ? fileId(input.file) : input.source;
  return useQuery({
    queryKey: ['plugin-preview', key, input?.plugin ?? ''],
    queryFn: () => api.plugins.preview(input as PluginInput),
    enabled: !!input,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
}

export function usePluginUpdateCheck(id: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: ['plugin-update', id],
    queryFn: () => api.plugins.update(id as string, { apply: false }),
    enabled: !!id,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
}

function useInvalidatePlugins() {
  const qc = useQueryClient();
  const invalidateSkills = useInvalidateSkills();
  return () => Promise.all([qc.invalidateQueries({ queryKey: ['plugins'] }), invalidateSkills()]);
}

export function useInstallPlugin() {
  const api = useApi();
  const invalidate = useInvalidatePlugins();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ input, commit, skills }: { input: PluginInput; commit: string; skills: string[] }) =>
      api.plugins.install(input, commit, skills),
    onSuccess: invalidate,
  });
}

export function useSetPluginEnabled() {
  const api = useApi();
  const invalidate = useInvalidatePlugins();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) => api.plugins.setEnabled(id, enabled),
    onSuccess: invalidate,
  });
}

export function useApplyPluginUpdate() {
  const api = useApi();
  const invalidate = useInvalidatePlugins();
  return useMutation({
    meta: { handled: true },
    mutationFn: ({ id, commit, skills }: { id: string; commit: string; skills: string[] }) =>
      api.plugins.update(id, { apply: true, commit, skills }),
    onSuccess: invalidate,
  });
}

export function useRemovePlugin() {
  const api = useApi();
  const invalidate = useInvalidatePlugins();
  return useMutation({
    meta: { handled: true },
    mutationFn: (id: string) => api.plugins.remove(id),
    onSuccess: invalidate,
  });
}
