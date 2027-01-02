// Interface implemented by both the mock and HTTP clients.

import type {
  Agent,
  AgentGraph,
  AgentUsage,
  AvailableModel,
  CompactResult,
  ContextCompaction,
  Decision,
  PlanTask,
  ChatAttachment,
  ChatMessage,
  ChatSendOptions,
  HelperStatus,
  Transcription,
  CoverageHostEntry,
  CoverageStats,
  CreateFindingInput,
  CreateInterceptionRuleInput,
  CreateKnowledgeInput,
  CreateReportInput,
  DecideInterceptionEventInput,
  EmbeddingIndex,
  EmbeddingStatus,
  EngagementMemory,
  EventMsg,
  FileMeta,
  Finding,
  FindingHistoryEntry,
  FindingStatus,
  Host,
  InterceptionEvent,
  InterceptionMode,
  InterceptionRule,
  IntelGraph,
  ID,
  KnowledgeEntry,
  Listener,
  ListQuery,
  LootItem,
  MemoryCount,
  MemorySearchInput,
  NgrokStatus,
  Notification,
  NotificationFeed,
  Proxy,
  ProviderCatalogEntry,
  ProviderKeyStatus,
  EvidenceEntry,
  ProxyEntry,
  ProxyTestResult,
  RecentRun,
  Report,
  Run,
  RunContext,
  Server,
  ServerRole,
  ServerTestResult,
  Session,
  SessionKind,
  StartSessionResult,
  SessionServer,
  NoiseProfile,
  SetProviderKeyInput,
  SetupStatus,
  UpdateFindingInput,
  UpdateKnowledgeInput,
  UpdateProxyInput,
  CreateVpnProfileInput,
  UpdateVpnProfileInput,
  VpnProfile,
  VpnTestResult,
  UpdateServerInput,
  Settings,
  Shell,
  Plugin,
  PluginDetail,
  PluginInput,
  PluginInstallResult,
  PluginPreview,
  PluginUpdateInput,
  PluginUpdateResult,
  Skill,
  SkillDetail,
  User,
  Capabilities,
  HealthStatus,
  SystemVersion,
  UpdateStarted,
  ReleasesInfo,
  UpdateChecks,
  UpdateStatus,
  UpdateRecord,
  ImageInfo,
} from './types';

export type Unsubscribe = () => void;

export type LinkListener = (up: boolean) => void;

export interface BrowserOwnerState {
  owner: 'operator' | 'agent';
  claim?: string | null;
  rev?: number;
}

export interface CreateSessionInput {
  name: string;
  client: string;
  kind?: SessionKind;
  source?: string;
  scope: string[];
  targets: string[];
  exclusions?: string[];
  roe?: string;
  brief?: string;
  serverId?: ID;
  proxyId?: ID;
  vpnProfileId?: ID;
  provider?: string;
  model?: string;
  noiseProfile?: NoiseProfile;
  interceptionMode?: InterceptionMode;
  servers?: AttachServerInput[];
}

export interface AttachServerInput {
  serverId: ID;
  role: ServerRole;
}

export interface UpdateSessionInput {
  name?: string;
  client?: string;
  kind?: SessionKind;
  source?: string;
  scope?: string[];
  targets?: string[];
  exclusions?: string[];
  roe?: string;
  brief?: string;
  status?: 'active' | 'archived';
  noiseProfile?: NoiseProfile;
  interceptionMode?: InterceptionMode;
  serverId?: ID | null;
  proxyId?: ID | null;
  vpnProfileId?: ID | null;
  provider?: string;
  model?: string;
  servers?: AttachServerInput[];
}

export interface CreateDraftSessionInput {
  text?: string;
  attachments?: ChatAttachment[];
}

export interface CreateRunInput {
  name?: string;
  model?: string;
  provider?: string;
  instruction?: string;
}

export interface OpenShellInput {
  kind: Shell['kind'];
  label?: string;
}

export interface CreateServerInput {
  name: string;
  host: string;
  region?: string;
  username?: string;
  authMethod?: 'password' | 'key';
  password?: string;
  privateKey?: string;
}

export interface CreateProxyInput {
  label: string;
  url: string;
  kind: Proxy['kind'];
  auth: 'open' | 'credentials';
  username?: string;
  password?: string;
}

export interface ApiClient {
  reconnectLive?(): void;
  auth: {
    firstRun(): Promise<{ needsSetup: boolean; adminPasswordHint?: string }>;
    login(username: string, password: string): Promise<User>;
    me(): Promise<User | null>;
    logout(): Promise<void>;
  };
  sessions: {
    list(params?: ListQuery): Promise<Session[]>;
    get(id: string): Promise<Session>;
    create(input: CreateSessionInput): Promise<Session>;
    createDraft(input: CreateDraftSessionInput): Promise<Session>;
    start(id: string): Promise<StartSessionResult>;
    update(id: string, input: UpdateSessionInput): Promise<Session>;
    remove(id: string): Promise<void>;
    setActiveRun(id: string, runId: string): Promise<Session>;
  };
  sessionServers: {
    list(sessionId: string): Promise<SessionServer[]>;
    attach(sessionId: string, input: AttachServerInput): Promise<SessionServer[]>;
    detach(sessionId: string, serverId: string, role: ServerRole): Promise<SessionServer[]>;
  };
  files: {
    list(sessionId: string): Promise<FileMeta[]>;
    forFinding(sessionId: string, findingId: string): Promise<FileMeta[]>;
    upload(sessionId: string, file: File, kind?: string): Promise<FileMeta>;
    attach(sessionId: string, file: Blob, name: string, opts?: { voice?: boolean }): Promise<ChatAttachment>;
    remove(fileId: string): Promise<void>;
    downloadUrl(fileId: string): string;
    viewUrl(fileId: string): string;
    thumbUrl(fileId: string): string;
  };
  intel: {
    get(sessionId: string): Promise<IntelGraph>;
  };
  runs: {
    list(sessionId: string, params?: ListQuery): Promise<Run[]>;
    recent(limit?: number): Promise<RecentRun[]>;
    get(id: string): Promise<Run>;
    create(sessionId: string, input: CreateRunInput): Promise<Run>;
    pause(id: string): Promise<Run>;
    resume(id: string): Promise<Run>;
    stop(id: string): Promise<Run>;
    plan(runId: string): Promise<PlanTask[]>;
    retryPlanning(runId: string): Promise<void>;
    decisions(runId: string, params?: ListQuery): Promise<Decision[]>;
    context(runId: string): Promise<RunContext>;
    compactions(runId: string): Promise<ContextCompaction[]>;
    compact(runId: string, focus?: string): Promise<CompactResult>;
  };
  agents: {
    graph(runId: string): Promise<AgentGraph>;
    get(id: string): Promise<Agent>;
    subscribe(runId: string, cb: (usage: AgentUsage) => void, onLink?: LinkListener): Unsubscribe;
  };
  findings: {
    list(sessionId: string, params?: ListQuery): Promise<Finding[]>;
    get(id: string): Promise<Finding>;
    create(sessionId: string, input: CreateFindingInput): Promise<Finding>;
    update(id: string, input: UpdateFindingInput): Promise<Finding>;
    history(id: string): Promise<FindingHistoryEntry[]>;
    verify(id: string): Promise<Finding>;
    setStatus(id: string, status: FindingStatus): Promise<Finding>;
    merge(primaryId: string, duplicateIds: string[]): Promise<Finding>;
    retest(sessionId: string, findingId: string): Promise<Finding>;
    retestAll(sessionId: string): Promise<{ queued: number }>;
  };
  shells: {
    list(sessionId: string, params?: ListQuery): Promise<Shell[]>;
    open(sessionId: string, input: OpenShellInput): Promise<Shell>;
    write(id: string, data: string): Promise<void>;
    close(id: string): Promise<void>;
  };
  listeners: {
    list(sessionId: string, params?: ListQuery): Promise<Listener[]>;
  };
  proxy: {
    history(sessionId: string, params?: ListQuery): Promise<ProxyEntry[]>;
    evidence(sessionId: string, findingId: string): Promise<EvidenceEntry[]>;
    bindEvidence(sessionId: string, findingId: string, entryIds: string[]): Promise<EvidenceEntry[]>;
  };
  attackSurface: {
    hosts(sessionId: string, params?: ListQuery): Promise<Host[]>;
  };
  loot: {
    list(sessionId: string, params?: ListQuery): Promise<LootItem[]>;
  };
  coverage: {
    stats(sessionId: string): Promise<CoverageStats>;
    hosts(sessionId: string): Promise<CoverageHostEntry[]>;
  };
  reports: {
    list(sessionId: string, params?: ListQuery): Promise<Report[]>;
    get(id: string): Promise<Report>;
    create(sessionId: string, input: CreateReportInput): Promise<Report>;
    remove(id: string): Promise<void>;
  };
  settings: {
    get(): Promise<Settings>;
    save(next: Settings): Promise<Settings>;
    providers(): Promise<ProviderCatalogEntry[]>;
    providerKeys(): Promise<ProviderKeyStatus[]>;
    setProviderKey(input: SetProviderKeyInput): Promise<ProviderKeyStatus>;
    removeProviderKey(providerId: string): Promise<void>;
    availableModels(): Promise<AvailableModel[]>;
    modelCatalog(): Promise<AvailableModel[]>;
    helpers(main?: { runId?: string; provider?: string; model?: string }): Promise<HelperStatus[]>;
    embeddings(): Promise<EmbeddingStatus>;
    ngrokStatus(): Promise<NgrokStatus>;
    setNgrokToken(token: string): Promise<NgrokStatus>;
    clearNgrokToken(): Promise<void>;
    setupStatus(): Promise<SetupStatus>;
    dismissSetupAction(action: string): Promise<SetupStatus>;
  };
  servers: {
    list(params?: ListQuery): Promise<Server[]>;
    get(id: string): Promise<Server>;
    create(input: CreateServerInput): Promise<Server>;
    update(id: string, input: UpdateServerInput): Promise<Server>;
    test(id: string): Promise<ServerTestResult>;
    remove(id: string): Promise<void>;
  };
  proxies: {
    list(params?: ListQuery): Promise<Proxy[]>;
    get(id: string): Promise<Proxy>;
    create(input: CreateProxyInput): Promise<Proxy>;
    update(id: string, input: UpdateProxyInput): Promise<Proxy>;
    test(id: string): Promise<ProxyTestResult>;
    remove(id: string): Promise<void>;
  };
  vpn: {
    list(params?: ListQuery): Promise<VpnProfile[]>;
    get(id: string): Promise<VpnProfile>;
    create(input: CreateVpnProfileInput): Promise<VpnProfile>;
    update(id: string, input: UpdateVpnProfileInput): Promise<VpnProfile>;
    test(id: string, serverId?: string): Promise<VpnTestResult>;
    remove(id: string): Promise<void>;
    reconnect(sessionId: string): Promise<Session>;
    disconnect(sessionId: string): Promise<Session>;
  };
  chat: {
    history(runId: string, params?: ListQuery): Promise<ChatMessage[]>;
    sessionHistory(sessionId: string, params?: ListQuery): Promise<ChatMessage[]>;
    send(runId: string, text: string, opts?: ChatSendOptions): Promise<ChatMessage>;
    queue(runId: string): Promise<ChatMessage[]>;
    unqueue(runId: string, messageId: string): Promise<void>;
    sendQueued(runId: string, messageId: string): Promise<void>;
    stopReply(runId: string, messageId?: string): Promise<void>;
    replyInProgress(runId: string): Promise<{ messageId: string | null }>;
    transcribe(runId: string, fileId: string): Promise<Transcription>;
    speech(messageId: string): Promise<Blob>;
    subscribe(runId: string, cb: (m: ChatMessage) => void, onLink?: LinkListener): Unsubscribe;
  };
  events: {
    history(runId: string, params?: ListQuery): Promise<EventMsg[]>;
    sessionHistory(sessionId: string, params?: ListQuery): Promise<EventMsg[]>;
    subscribe(runId: string, cb: (e: EventMsg) => void, onLink?: LinkListener): Unsubscribe;
  };
  shellIO: {
    subscribe(shellId: string, cb: (chunk: string, end?: number, stream?: string) => void, onLink?: LinkListener): Unsubscribe;
  };
  browser: {
    start(sessionId: string): Promise<{ ok: boolean; detail?: string; owner?: 'operator' | 'agent' }>;
    control(
      sessionId: string,
      owner: 'operator' | 'agent',
      options?: { claim?: string; ifHeld?: boolean },
    ): Promise<{ owner: string; claim?: string | null; rev?: number }>;
    subscribe(sessionId: string, cb: (state: BrowserOwnerState) => void): Unsubscribe;
    vncUrl(sessionId: string): string;
  };
  device: {
    screenUrl(sessionId: string): string;
  };
  system: {
    health(): Promise<HealthStatus>;
    version(): Promise<SystemVersion>;
    update(): Promise<UpdateStarted>;
    capabilities(): Promise<Capabilities>;
    releases(): Promise<ReleasesInfo>;
    checkReleases(): Promise<ReleasesInfo>;
    updateChecks(): Promise<UpdateChecks>;
    updateStatus(): Promise<UpdateStatus>;
    updateHistory(): Promise<UpdateRecord[]>;
    kali(): Promise<ImageInfo>;
    mobile(): Promise<ImageInfo>;
  };
  notifications: {
    list(params?: { limit?: number; unread?: boolean; kind?: string }): Promise<NotificationFeed>;
    markRead(id: string): Promise<NotificationFeed>;
    markAllRead(): Promise<NotificationFeed>;
    subscribe(cb: (n: Notification) => void): Unsubscribe;
  };
  interceptions: {
    listRules(sessionId: string): Promise<InterceptionRule[]>;
    createRule(sessionId: string, input: CreateInterceptionRuleInput): Promise<InterceptionRule>;
    deleteRule(sessionId: string, ruleId: string): Promise<void>;
    listEvents(sessionId: string, params?: ListQuery): Promise<InterceptionEvent[]>;
    decideEvent(sessionId: string, eventId: string, input: DecideInterceptionEventInput): Promise<InterceptionEvent>;
  };
  memory: {
    engagements(params?: ListQuery): Promise<EngagementMemory[]>;
    engagementCount(params?: ListQuery): Promise<MemoryCount>;
    knowledge(params?: ListQuery): Promise<KnowledgeEntry[]>;
    knowledgeCount(params?: ListQuery): Promise<MemoryCount>;
    knowledgeEntry(id: string): Promise<KnowledgeEntry>;
    createKnowledge(input: CreateKnowledgeInput): Promise<KnowledgeEntry>;
    updateKnowledge(id: string, input: UpdateKnowledgeInput): Promise<KnowledgeEntry>;
    deleteKnowledge(id: string): Promise<void>;
    index(): Promise<EmbeddingIndex>;
    search(input: MemorySearchInput): Promise<Array<EngagementMemory | KnowledgeEntry>>;
  };
  skills: {
    list(): Promise<Skill[]>;
    get(name: string): Promise<SkillDetail>;
    save(name: string, body: string): Promise<SkillDetail>;
    setEnabled(name: string, enabled: boolean): Promise<SkillDetail>;
    remove(name: string): Promise<void>;
  };
  plugins: {
    list(): Promise<Plugin[]>;
    get(id: string): Promise<PluginDetail>;
    preview(input: PluginInput): Promise<PluginPreview>;
    install(input: PluginInput, commit: string, skills: string[]): Promise<PluginInstallResult>;
    setEnabled(id: string, enabled: boolean): Promise<PluginDetail>;
    update(id: string, input: PluginUpdateInput): Promise<PluginUpdateResult>;
    remove(id: string): Promise<void>;
  };
}
