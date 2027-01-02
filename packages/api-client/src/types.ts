// Domain model shared by the mock and HTTP clients.

export type ID = string;
export type ISODate = string;

export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';
export type RunStatus = 'queued' | 'running' | 'paused' | 'completed' | 'failed' | 'stopped' | 'planning';
export type RunKind = 'engagement' | 'planning';
export type SessionStatus = 'planning' | 'active' | 'archived';
export type AgentStatus = 'running' | 'waiting' | 'done' | 'idle' | 'failed';
export type FindingStatus = 'candidate' | 'verified' | 'dismissed' | 'inconclusive' | 'fixed' | 'accepted_risk';
export type ShellKind = 'tool' | 'interactive' | 'reverse';
export type ShellStatus = 'running' | 'idle' | 'closed';

export interface User {
  id: ID;
  username: string;
  role: 'admin' | 'operator';
}

export type NotificationKind =
  | 'run_completed'
  | 'run_failed'
  | 'finding'
  | 'report_ready'
  | 'report_failed'
  | 'infra'
  | 'operator_question'
  | 'operator_approval'
  | 'update_available';

export interface Notification {
  id: ID;
  kind: NotificationKind;
  title: string;
  body?: string;
  /** In-app route to open, relative to the app root, e.g. "sessions/ses-1". */
  link?: string;
  read: boolean;
  createdAt: ISODate;
}

export interface NotificationFeed {
  items: Notification[];
  unread: number;
}

export type SessionKind = 'network' | 'code' | 'general' | 'osint' | 'mobile';
export type NoiseProfile = 'quiet' | 'balanced' | 'aggressive';

/** A red-team project. */
export interface Session {
  id: ID;
  name: string;
  client: string;
  /** 'network' = web/host pentest, 'code' = source-code security scan. */
  kind: SessionKind;
  /** For a code scan: a public git repo URL or a local folder path. */
  source?: string;
  scope: string[];
  targets: string[];
  exclusions: string[];
  status: SessionStatus;
  /** Rules of engagement. */
  roe?: string;
  brief?: string;
  createdAt: ISODate;
  /** Latest run start, activity entry or chat message; the creation time before any run. */
  lastActiveAt?: ISODate | null;
  activeRunId?: ID;
  /** Saved server where runs execute (undefined = local). */
  serverId?: ID;
  /** Saved proxy runs egress through (undefined = direct). */
  proxyId?: ID;
  vpnProfileId?: ID;
  vpnState?: VpnState;
  /** Default LLM provider/model for runs in this session. */
  provider?: string;
  model?: string;
  noiseProfile: NoiseProfile;
  interceptionMode: InterceptionMode;
  findingsCount: number;
  severityCounts: Record<Severity, number>;
  /** Servers attached to this session by role. */
  servers: SessionServer[];
  /** Status of the live run, or of the newest run when none is live. Empty before the first run. */
  runStatus?: RunStatus | null;
  waitingRunId?: ID | null;
  waitingForOperator?: OperatorWait | null;
}

/** How an attached server is used within a session. */
export type ServerRole = 'execution' | 'mobile' | 'pivot';

/** A server bound to a session in a given role. */
export interface SessionServer {
  serverId: ID;
  role: ServerRole;
}

/** An OSINT intel entity (person, email, username, org, profile, breach, …). */
export interface IntelEntity {
  id: ID;
  type: string;
  value: string;
  label: string;
  source: string;
  meta: Record<string, unknown>;
  createdAt: ISODate;
}

export interface IntelRelation {
  fromId: ID;
  toId: ID;
  label: string;
}

export interface IntelGraph {
  entities: IntelEntity[];
  relations: IntelRelation[];
}

/** A file staged in a session (uploaded app/source, or an extracted artifact). */
export interface FileMeta {
  id: ID;
  sessionId?: ID;
  filename: string;
  kind: string;
  contentType: string;
  size: number;
  visibility: string;
  source: string;
  findingId?: ID;
  createdAt: ISODate;
}

/** One execution against a session's targets. */
export interface Run {
  id: ID;
  sessionId: ID;
  name: string;
  kind?: RunKind;
  instruction?: string;
  status: RunStatus;
  phase: string;
  startedAt: ISODate;
  /** Active time booked so far. While the run is active, add the time since activeSince. */
  elapsedSec: number;
  activeSince?: ISODate | null;
  tokens: number;
  inputTokens?: number;
  outputTokens?: number;
  costUsd: number;
  model: string;
  provider?: string | null;
  budgetTokens?: number;
  failureReason?: string | null;
  findingCount?: number;
  messageCount?: number;
  plan?: PlanTask[];
  waitingForOperator?: OperatorWait | null;
}

export type OperatorWaitKind = 'question' | 'approval';

export interface OperatorWait {
  kind?: OperatorWaitKind;
  messageId: ID | null;
  askedAt: ISODate | null;
  question: string;
  eventId?: ID | null;
  toolName?: string | null;
  pendingCount?: number;
}

export interface RecentRun extends Run {
  sessionName: string;
  lastActivityAt: ISODate;
}

export type PlanTaskStatus = 'pending' | 'in_progress' | 'done' | 'dropped';

export interface PlanTask {
  id: ID;
  title: string;
  status: PlanTaskStatus;
  note?: string | null;
}

export interface Agent {
  id: ID;
  runId: ID;
  name: string;
  role: string;
  status: AgentStatus;
  parentId?: ID;
  action: string;
  calls: number;
  objectiveId?: ID | null;
  objective?: string | null;
  startedAt?: ISODate | null;
  finishedAt?: ISODate | null;
  outcome?: string | null;
  findingsCount?: number | null;
  model?: string | null;
  contextTokens?: number | null;
  contextWindow?: number | null;
  contextEstimated?: boolean;
  inputTokens?: number;
  outputTokens?: number;
  costUsd?: number;
  compactions?: number;
}

export type AgentUsage = Pick<
  Agent,
  | 'id'
  | 'runId'
  | 'name'
  | 'model'
  | 'contextTokens'
  | 'contextWindow'
  | 'contextEstimated'
  | 'inputTokens'
  | 'outputTokens'
  | 'costUsd'
  | 'compactions'
>;

export type CompactionTrigger = 'auto' | 'manual' | 'overflow';
export type CompactionMethod = 'summary' | 'clip' | 'facts';

export interface ContextCompaction {
  id: ID;
  runId: ID;
  agentId?: ID | null;
  agent: string;
  trigger: CompactionTrigger;
  method: CompactionMethod;
  focus?: string | null;
  model?: string | null;
  tokensBefore: number;
  tokensAfter: number;
  window?: number | null;
  messagesDropped: number;
  summary: string;
  facts: string;
  note?: string | null;
  costUsd: number;
  ts: ISODate;
}

export interface RunContext {
  runId: ID;
  agent: Agent | null;
  autoCompact: boolean;
  compactAtTokens: number | null;
  pending: boolean;
}

export interface CompactResult {
  status: 'next_step' | 'started';
}

export interface AgentEdge {
  from: ID;
  to: ID;
}

export interface AgentGraph {
  nodes: Agent[];
  edges: AgentEdge[];
}

export type RetestStatus = 'reproducible' | 'fixed' | 'inconclusive';

export interface Finding {
  id: ID;
  sessionId: ID;
  runId?: ID | null;
  title: string;
  severity: Severity;
  cvss: number;
  cvssVector?: string | null;
  cwe?: string | null;
  references?: string[];
  location: string;
  status: FindingStatus;
  description?: string | null;
  evidenceRequest?: string;
  evidenceResponse?: string;
  remediation?: string | null;
  verificationMethod?: string;
  retestStatus?: RetestStatus | null;
  retestAt?: ISODate | null;
  retestEvidence?: string | null;
  decisionId?: string | null;
  createdBy?: string | null;
  updatedAt?: ISODate | null;
  createdAt: ISODate;
}

export interface CreateFindingInput {
  title: string;
  severity: Severity;
  cvss?: number | null;
  cvssVector?: string | null;
  cwe?: string | null;
  references?: string[];
  location?: string;
  description?: string | null;
  remediation?: string | null;
  status?: FindingStatus;
}

export interface UpdateFindingInput {
  title?: string;
  severity?: Severity;
  cvss?: number;
  cvssVector?: string | null;
  cwe?: string | null;
  references?: string[];
  location?: string;
  description?: string | null;
  remediation?: string | null;
}

export type FindingHistoryAction = 'created' | 'edited' | 'status_changed';

export interface FindingFieldChange {
  from: unknown;
  to: unknown;
}

export interface FindingHistoryEntry {
  id: ID;
  findingId: ID;
  sessionId: ID;
  action: FindingHistoryAction;
  actor: string;
  changes: Record<string, FindingFieldChange>;
  createdAt: ISODate;
}

/** A terminal: agent tool output, an interactive shell, or a caught reverse shell. */
export interface Shell {
  id: ID;
  sessionId: ID;
  kind: ShellKind;
  label: string;
  status: ShellStatus;
  host?: string;
  remoteAddr?: string;
  pty: boolean;
  buffer: string;
  bufferEnd?: number | null;
  bufferStream?: string | null;
}

export interface Listener {
  id: ID;
  sessionId: ID;
  kind: 'tcp' | 'tls' | 'http';
  bind: string;
  status: 'listening' | 'stopped';
  sessions: number;
}

/** A row in a session's HTTP intercept history. */
export interface ProxyEntry {
  id: ID;
  method: string;
  url: string;
  status: number;
  length: string;
  ts: ISODate;
  requestHeaders?: string;
  requestBody?: string;
  responseHeaders?: string;
  responseBody?: string;
  contentType?: string;
  findingId?: ID;
}

export interface EvidenceEntry {
  id: ID;
  method: string;
  url: string;
  status: number;
  contentType?: string;
  requestHeaders?: string;
  requestBody?: string;
  responseHeaders?: string;
  responseBody?: string;
  findingId?: ID;
  findingTitle?: string;
  ts: ISODate;
}

export type InterceptionMode = 'autonomous' | 'supervised' | 'rules';
export type InterceptionPatternType = 'literal' | 'regex' | 'prefix';
export type InterceptionAction = 'pause' | 'allow' | 'deny';
export type InterceptionEventStatus = 'pending' | 'approved' | 'denied' | 'timeout';
export type InterceptionDecider = 'human' | 'rule' | 'system' | 'timeout';

export interface InterceptionRule {
  id: ID;
  sessionId: ID;
  pattern: string;
  patternType: InterceptionPatternType;
  toolFilter?: string;
  action: InterceptionAction;
  createdAt: ISODate;
}

export interface InterceptionEvent {
  id: ID;
  runId: ID;
  sessionId: ID;
  agentId?: string;
  toolName: string;
  arguments: Record<string, unknown>;
  ruleId?: string;
  status: InterceptionEventStatus;
  decidedBy?: InterceptionDecider;
  decidedAt?: ISODate;
  createdAt: ISODate;
}

export interface CreateInterceptionRuleInput {
  pattern: string;
  patternType?: InterceptionPatternType;
  toolFilter?: string;
  action?: InterceptionAction;
}

export interface DecideInterceptionEventInput {
  status: 'approved' | 'denied';
  approveToolForRun?: boolean;
}

export type EventType = 'tool' | 'finding' | 'net' | 'steer' | 'error' | 'thought' | 'plan' | 'panel_hint' | 'knowledge' | 'compaction';

export interface EventMsg {
  id: ID;
  ts: ISODate;
  runId: ID;
  source: string;
  agentId?: ID | null;
  type: EventType;
  text: string;
}

export interface KnowledgeUseEntry {
  id: ID;
  text: string;
  category: string;
  source: string | null;
}

export type DecisionOutcome = 'pending' | 'ok' | 'error' | 'blocked' | 'interrupted';

export interface Decision {
  id: ID;
  runId: ID;
  sessionId: ID;
  parentId?: ID | null;
  agent: string;
  agentId?: ID | null;
  intent: string;
  tool: string;
  args: string;
  resultSummary: string;
  outcome: DecisionOutcome;
  rationale: string;
  tokens: number;
  ts: ISODate;
}

/** Search, pagination, and filter controls accepted by list endpoints. */
export interface ListQuery {
  q?: string;
  limit?: number;
  offset?: number;
  [key: string]: string | number | boolean | undefined;
}

export type AttachmentKind = 'image' | 'file' | 'audio' | 'video';

export interface ChatAttachment {
  fileId: string;
  filename: string;
  contentType: string;
  size: number;
  kind?: AttachmentKind | null;
  inline?: boolean;
  voice?: boolean;
  durationMs?: number | null;
  transcript?: string | null;
  transcribedBy?: string | null;
  derivedText?: string | null;
  derivedBy?: string | null;
  unreadable?: string | null;
}

export interface Transcription {
  text: string;
  model: string;
  costUsd: number;
}

export type HelperTask = 'see_image' | 'read_file' | 'hear_audio' | 'watch_video' | 'speak' | 'draw';

export interface HelperModelRef {
  provider: string;
  model: string;
  main?: boolean;
}

export interface HelperStatus {
  task: HelperTask;
  label: string;
  configured: HelperModelRef | null;
  effective: HelperModelRef | null;
  native: boolean;
  available: boolean;
  mainUnknown?: boolean;
  reason: string;
  enableWith: string[];
  options: AvailableModel[];
}

export interface EmbeddingChoice {
  mode: 'automatic' | 'local' | 'provider';
  provider?: string;
  model?: string;
}

export interface EmbeddingOption extends AvailableModel {
  dimension?: number | null;
}

export interface EmbeddingStatus {
  configured: EmbeddingChoice;
  effective: EmbeddingOption;
  local: EmbeddingOption;
  available: boolean;
  reason: string;
  options: EmbeddingOption[];
}

export interface ChatSendOptions {
  attachments?: ChatAttachment[];
  priority?: boolean;
  playbooks?: string[];
}

export interface ChatMessage {
  id: ID;
  runId: ID;
  role: 'operator' | 'assistant';
  text: string;
  /** On an assistant message, marks a question with quick replies. */
  options?: string[];
  attachments?: ChatAttachment[] | null;
  priority?: boolean;
  playbooks?: string[] | null;
  card?: ChatCard | null;
  ts: ISODate;
  /** The chat was busy, so the message waits for the reply before it. */
  queued?: boolean;
}

export interface SessionSettingsValues {
  name: string;
  client: string;
  kind: SessionKind;
  source: string;
  scope: string[];
  targets: string[];
  exclusions: string[];
  serverId: string;
  proxyId: string;
  vpnProfileId: string;
  servers: { serverId: ID; role: 'pivot' | 'mobile' }[];
  provider: string;
  model: string;
  noiseProfile: NoiseProfile;
  interceptionMode: InterceptionMode;
  roe: string;
  brief: string;
}

export type SettingsField = keyof SessionSettingsValues;

export type ChatCard =
  | { type: 'settings'; values: SessionSettingsValues; changed: SettingsField[] }
  | { type: 'start'; summary: string; values: SessionSettingsValues }
  | { type: 'retry' }
  | { type: 'stopped' };

export interface StartSessionResult {
  session: Session;
  run: Run;
}

export interface HostPort {
  port: number;
  service: string;
  version?: string;
}

export interface Host {
  id: ID;
  sessionId: ID;
  host: string;
  ip?: string;
  ports: HostPort[];
  tech: string[];
  source: string;
}

export type LootKind = 'credential' | 'token' | 'file' | 'hash';

export interface LootItem {
  id: ID;
  sessionId: ID;
  kind: LootKind;
  label: string;
  value: string;
  source: string;
  ts: ISODate;
}

export interface ProviderCatalogEntry {
  id: string;
  label: string;
  models: string[];
  needsKey: boolean;
}

/** Whether a provider has an API key stored. */
export interface ProviderKeyStatus {
  providerId: string;
  hasKey: boolean;
  unreadable?: boolean;
  apiBase?: string | null;
}

export interface SetProviderKeyInput {
  providerId: string;
  apiKey: string;
  apiBase?: string | null;
}

/** A model available from a keyed or keyless provider. */
export interface AvailableModel {
  provider: string;
  providerLabel: string;
  model: string;
  inputPrice?: number | null;
  outputPrice?: number | null;
  priceNote?: string | null;
  context?: number | null;
  maxOutput?: number | null;
  input?: string[] | null;
  output?: string[] | null;
}

export interface NgrokStatus {
  configured: boolean;
}

export interface SetupStatus {
  hasAiKey: boolean;
  hasNgrok: boolean;
  dismissed: string[];
}

export type ExecutionBackendKind = 'local-docker' | 'ssh-vps';
export type ReasoningEffort = 'low' | 'medium' | 'high' | 'xhigh';

export interface Settings {
  llm: {
    provider: string;
    model: string;
    apiKey: string;
    apiBase?: string;
    reasoningEffort: ReasoningEffort;
    fallbacks?: { provider: string; model: string }[];
    rotation?: 'off' | 'executors';
    helpers?: Partial<Record<HelperTask, HelperModelRef>>;
    embedding?: EmbeddingChoice;
  };
  execution: {
    backend: ExecutionBackendKind;
    dockerImage: string;
    mobileDockerImage: string;
    sshHost?: string;
    sshUser?: string;
    learnFromRuns: boolean;
    autoCompact?: boolean;
    compactAtPercent?: number;
    agentTokenCap?: number;
  };
  scope: {
    allowPrivateTargets: boolean;
    requestsPerSecond: number;
  };
  proxy: {
    enabled: boolean;
    url?: string;
    rotation: 'off' | 'roundrobin' | 'random';
  };
  report: {
    companyName: string;
    classification: string;
    contact?: string;
    logoDataUrl?: string;
  };
  notifications: {
    runFinished: boolean;
    runFailed: boolean;
    criticalFindings: boolean;
    reportReady: boolean;
    infra: boolean;
    operatorQuestions: boolean;
    updates: boolean;
  };
}

export type ReportFormat = 'pdf' | 'json' | 'sarif';
export type ReportStatus = 'draft' | 'generating' | 'ready' | 'failed';

export interface Report {
  id: ID;
  sessionId: ID;
  title: string;
  status: ReportStatus;
  format: string;
  fileId?: ID;
  formats: ReportFormat[];
  artifacts: Partial<Record<ReportFormat, ID>>;
  summary?: string;
  error?: string;
  createdAt: ISODate;
}

export interface CreateReportInput {
  title: string;
  formats?: ReportFormat[];
}

/** A remote execution host (VPS or remote Docker). */
export type ServerStatus = 'connected' | 'offline' | 'provisioning' | 'unchecked' | 'error';

export interface Server {
  id: ID;
  name: string;
  host: string;
  username?: string;
  ip?: string;
  region?: string;
  status: ServerStatus;
  cpu?: number;
  ramGb?: number;
  runningSessions: number;
  os?: string;
  latencyMs?: number;
  lastCheck?: ISODate;
  lastError?: string;
  vpnReady?: boolean;
  createdAt: ISODate;
}

export interface UpdateServerInput {
  name?: string;
  host?: string;
  region?: string;
  username?: string;
  authMethod?: 'key' | 'password';
  password?: string;
  privateKey?: string;
}

export interface ServerTestResult {
  ok: boolean;
  status: ServerStatus;
  latencyMs?: number;
  hostname?: string;
  os?: string;
  cpu?: number;
  ramGb?: number;
  ip?: string;
  vpnReady?: boolean;
  output: string;
  error?: string;
}

/** An upstream proxy in the rotation pool. */
export type ProxyKind = 'http' | 'https' | 'socks5';
export type ProxyHealth = 'healthy' | 'dead' | 'unchecked';

export interface Proxy {
  id: ID;
  label: string;
  url: string;
  kind: ProxyKind;
  status: ProxyHealth;
  auth?: 'open' | 'credentials';
  username?: string;
  latencyMs?: number;
  lastCheck?: ISODate;
  lastError?: string;
  egressIp?: string;
}

export interface UpdateProxyInput {
  label?: string;
  url?: string;
  kind?: ProxyKind;
  auth?: 'open' | 'credentials';
  username?: string;
  password?: string;
}

export type VpnKind = 'openvpn' | 'wireguard';
export type VpnHealth = 'connected' | 'failed' | 'unchecked';
export type VpnTunnelStatus = 'connecting' | 'connected' | 'reconnecting' | 'failed' | 'disconnected';

export interface VpnSummary {
  remoteHost?: string;
  remotePort?: number;
  protocol?: string;
  remotes?: number;
  peers?: number;
  inline: string[];
  hasInlineCerts: boolean;
  needsCredentials: boolean;
  redirectGateway: boolean;
  fullTunnel: boolean;
  routes: string[];
  addresses: string[];
  allowedIps: string[];
  dns: string[];
  hasPresharedKey: boolean;
  keepalive: boolean;
  warnings: string[];
}

export interface VpnConnectedSession {
  id: ID;
  name: string;
  tunnelIp?: string;
  routes: string[];
}

export interface VpnProfile {
  id: ID;
  name: string;
  kind: VpnKind;
  username?: string;
  hasPassword: boolean;
  summary: VpnSummary;
  status: VpnHealth;
  lastCheck?: ISODate;
  lastError?: string;
  tunnelIp?: string;
  routes: string[];
  sessions: number;
  connectedSessions: VpnConnectedSession[];
  createdAt: ISODate;
}

export interface CreateVpnProfileInput {
  name: string;
  kind?: VpnKind;
  config: string;
  username?: string;
  password?: string;
}

export interface UpdateVpnProfileInput {
  name?: string;
  config?: string;
  username?: string;
  password?: string;
}

export interface VpnTestResult {
  ok: boolean;
  status: 'connected' | 'failed';
  interface?: string;
  tunnelIp?: string;
  routes: string[];
  output: string;
  error?: string;
}

export interface VpnState {
  status: VpnTunnelStatus;
  profileId?: ID;
  kind?: VpnKind;
  interface?: string;
  tunnelIp?: string;
  routes: string[];
  error?: string;
  runId?: ID;
  kept?: boolean;
  updatedAt?: ISODate;
}

export interface ProxyTestResult {
  ok: boolean;
  status: ProxyHealth;
  latencyMs?: number;
  egressIp?: string;
  output: string;
  error?: string;
}

export interface SystemVersion {
  current: string;
  latest?: string | null;
  updateAvailable: boolean;
  checkedAt?: string | null;
}

export interface UpdateStarted {
  started: boolean;
  detail: string;
  id?: string | null;
}

export interface ReleaseNote {
  tag: string;
  version: string;
  name: string;
  publishedAt?: string | null;
  body: string;
  url: string;
  kaliVersion?: string | null;
  mobileVersion?: string | null;
}

export interface ReleasesInfo {
  current: string;
  latest?: string | null;
  updateAvailable: boolean;
  checkedAt?: string | null;
  error?: string | null;
  releases: ReleaseNote[];
}

export type UpdateCheckLevel = 'ok' | 'warn' | 'unknown';

export interface UpdateCheck {
  key: string;
  level: UpdateCheckLevel;
  title: string;
  detail: string;
}

export interface UpdateChecks {
  canUpdate: boolean;
  selfUpdate: boolean;
  reason: string;
  manualCommand: string;
  target?: string | null;
  checks: UpdateCheck[];
}

export type UpdateStepState = 'pending' | 'active' | 'done' | 'failed' | 'skipped';

export interface UpdateStep {
  key: string;
  label: string;
  state: UpdateStepState;
  startedAt?: string | null;
  finishedAt?: string | null;
}

export type UpdateResult = 'running' | 'succeeded' | 'failed' | 'unconfirmed';

export interface UpdateRecord {
  id: string;
  fromVersion: string;
  toVersion: string;
  startedBy: string;
  status: UpdateResult;
  error?: string | null;
  steps: UpdateStep[];
  startedAt: string;
  finishedAt?: string | null;
}

export interface UpdateStatus {
  current: string;
  update?: UpdateRecord | null;
}

export interface ImageInfo {
  image: string;
  inUse?: string | null;
  expected?: string | null;
  latestReleaseExpects?: string | null;
  differs?: boolean | null;
  pullCommand?: string | null;
  detail: string;
}

export interface FeatureAvailability {
  available: boolean;
  reason: string;
}

export interface HostInfo {
  dockerReachable: boolean;
  os: string;
  osType: string;
  kernel: string;
  arch: string;
  cpus: number;
  ramGb: number;
}

export interface Capabilities {
  host: HostInfo;
  features: Record<string, FeatureAvailability>;
}

export interface CoverageStats {
  totalHosts: number;
  testedHosts: number;
  coveragePct: number;
  totalHits: number;
}

export interface CoverageHostEntry {
  hostId: ID;
  host: string;
  ip?: string;
  tools: string[];
  hits: number;
  lastTested?: ISODate;
  tested: boolean;
}

export interface EngagementMemory {
  id: ID;
  sessionId: ID;
  runId: ID;
  summary: string;
  category: string;
  tags: string[];
  createdAt: ISODate;
}

export interface KnowledgeEntry {
  id: ID;
  content: string;
  category: string;
  tags: string[];
  sourceSessions: string[];
  confidence: number;
  source?: string | null;
  externalId?: string | null;
  license?: string | null;
  url?: string | null;
  createdAt: ISODate;
  updatedAt: ISODate;
}

export interface MemoryCount {
  total: number;
}

export interface EmbeddingIndex {
  model: string;
  total: number;
  indexed: number;
  running: boolean;
  available: boolean;
  reason: string;
}

export interface CreateKnowledgeInput {
  content: string;
  category?: string;
  tags?: string[];
  confidence?: number;
}

export interface UpdateKnowledgeInput {
  content?: string;
  category?: string;
  tags?: string[];
  confidence?: number;
}

export interface MemorySearchInput {
  query: string;
  limit?: number;
  category?: string;
}

export type SkillSource = 'builtin' | 'directory' | 'custom' | 'plugin';

export interface Skill {
  name: string;
  description: string;
  kinds: SessionKind[];
  keywords: string[];
  source: SkillSource;
  enabled: boolean;
  overridesBuiltin: boolean;
  customized: boolean;
  pluginId?: string | null;
  pluginName?: string | null;
  pluginEnabled?: boolean;
}

export interface SkillDetail extends Skill {
  tools: string[];
  publicTargetsOnly: boolean;
  body: string;
}

export interface Plugin {
  id: string;
  name: string;
  description: string;
  version: string;
  source: string;
  entry: string;
  commit: string;
  author: string;
  license: string;
  homepage: string;
  enabled: boolean;
  updatable: boolean;
  skillCount: number;
  installedAt: string;
  updatedAt: string;
}

export interface PluginSkill {
  name: string;
  description: string;
  enabled: boolean;
  edited: boolean;
}

export interface PluginDetail extends Plugin {
  skills: PluginSkill[];
}

export type PluginSkillKind = 'skill' | 'command' | 'rule' | 'context';

export interface PluginSkillPreview {
  name: string;
  path: string;
  kind: PluginSkillKind;
  description: string;
  size: number;
  valid: boolean;
  collides: boolean;
  reason: string | null;
  extraFiles: number;
  body: string;
}

export interface PluginEntry {
  name: string;
  description: string;
  source: string;
  folder: string;
  note: string;
}

export interface PluginLeftOut {
  kind: 'hooks' | 'mcp' | 'agents' | 'scripts' | 'binaries' | 'other';
  count: number;
}

export interface PluginPreview {
  name: string;
  description: string;
  version: string;
  author: string;
  license: string;
  homepage: string;
  source: string;
  commit: string;
  installedId: string | null;
  format: string;
  entry: string;
  entries: PluginEntry[];
  leftOut: PluginLeftOut[];
  skills: PluginSkillPreview[];
}

export type PluginInput = ({ source: string } | { file: File }) & { plugin?: string };

export interface PluginSkillNote {
  name: string;
  reason: string;
}

export interface PluginInstallResult {
  plugin: PluginDetail;
  installed: string[];
  skipped: PluginSkillNote[];
}

export interface PluginUpdateInput {
  apply: boolean;
  commit?: string;
  skills?: string[];
}

export interface PluginSkillChange {
  name: string;
  description: string;
  enabled: boolean;
  body: string;
  currentBody: string;
}

export interface PluginUpdateResult {
  applied: boolean;
  currentCommit: string;
  commit: string;
  version: string;
  added: PluginSkillPreview[];
  available: PluginSkillPreview[];
  changed: PluginSkillChange[];
  removed: string[];
  kept: PluginSkillNote[];
  skipped: PluginSkillNote[];
  plugin: PluginDetail;
}

export type HealthCheckState = 'ok' | 'down';

export interface HealthStatus {
  status: 'ok' | 'degraded';
  checks: {
    db: HealthCheckState;
    redis: HealthCheckState;
    storage: HealthCheckState;
  };
}
