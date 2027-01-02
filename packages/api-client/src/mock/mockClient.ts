// In-memory implementation of ApiClient with simulated latency and timer-driven event streams.

import type { ApiClient, BrowserOwnerState, Unsubscribe } from '../client';
import type {
  AttachmentKind,
  AvailableModel,
  ChatAttachment,
  ChatCard,
  ChatMessage,
  EmbeddingOption,
  EmbeddingStatus,
  HelperStatus,
  HelperTask,
  EventMsg,
  EvidenceEntry,
  Finding,
  FindingFieldChange,
  FindingHistoryAction,
  FindingHistoryEntry,
  FindingStatus,
  CoverageHostEntry,
  Host,
  InterceptionEvent,
  InterceptionRule,
  LootItem,
  Notification,
  Proxy,
  ProviderCatalogEntry,
  RecentRun,
  Run,
  RunStatus,
  Server,
  Session,
  SessionKind,
  SessionSettingsValues,
  Settings,
  Severity,
  PluginDetail,
  PluginEntry,
  PluginInput,
  PluginPreview,
  Skill,
  SkillDetail,
  VpnKind,
  VpnProfile,
} from '../types';
import { DEMO_SCREENSHOT, DEMO_VOICE } from './demoMedia';
import { roundHalfEvenOneDecimal } from '../cvss';
import { makeFixtures, shellLines } from './fixtures';
import { createContextMock } from './mockContext';
import { createKnowledgeMock, knowledgeEvents, mockKnowledge } from './mockKnowledge';
import { createMockSystem } from './mockSystem';

const delay = (ms = 140) => new Promise<void>((r) => setTimeout(r, ms));

const CONFIRM = /^\s*(?:y|yes|yep|yeah|ok|okay|sure|confirm(?:ed)?|go|go ahead|start|start it|start the run|start run|run it|do it|let'?s go|yes,? start(?: it| the run)?|go for it|proceed)\s*[.!]*\s*$/i;

function unprocessable(detail: string): Error {
  return Object.assign(new Error('422 Unprocessable Entity'), { status: 422, detail });
}

function notFound(detail: string): Error {
  return Object.assign(new Error(detail), { status: 404, detail });
}

const FINDING_SEVERITIES: readonly Severity[] = ['info', 'low', 'medium', 'high', 'critical'];
const DEFAULT_CVSS: Record<Severity, number> = { critical: 9.5, high: 8.0, medium: 5.5, low: 3.1, info: 0.0 };
const FINDING_STATUSES: readonly FindingStatus[] = [
  'candidate',
  'verified',
  'dismissed',
  'inconclusive',
  'fixed',
  'accepted_risk',
];
const CLOSED_FINDING_STATUSES: ReadonlySet<FindingStatus> = new Set(['dismissed', 'fixed', 'accepted_risk']);
const EDITABLE_FINDING_FIELDS = [
  'title',
  'severity',
  'cvss',
  'cvssVector',
  'cwe',
  'references',
  'location',
  'description',
  'remediation',
] as const;
const CREATED_FINDING_FIELDS = [...EDITABLE_FINDING_FIELDS, 'status'] as const;
const EDITABLE_FINDING_FIELD_SET = new Set<string>(EDITABLE_FINDING_FIELDS);
const MAX_REFERENCES = 10;

const CVSS_AV: Record<string, number> = { N: 0.85, A: 0.62, L: 0.55, P: 0.2 };
const CVSS_AC: Record<string, number> = { L: 0.77, H: 0.44 };
const CVSS_PR_U: Record<string, number> = { N: 0.85, L: 0.62, H: 0.27 };
const CVSS_PR_C: Record<string, number> = { N: 0.85, L: 0.68, H: 0.5 };
const CVSS_UI: Record<string, number> = { N: 0.85, R: 0.62 };
const CVSS_CIA: Record<string, number> = { H: 0.56, L: 0.22, N: 0.0 };
const CVSS_BASE_KEYS = ['AV', 'AC', 'PR', 'UI', 'S', 'C', 'I', 'A'] as const;
const CVSS_OPTIONAL_METRICS: Record<string, readonly string[]> = {
  E: ['X', 'U', 'P', 'F', 'H'],
  RL: ['X', 'O', 'T', 'W', 'U'],
  RC: ['X', 'U', 'R', 'C'],
  CR: ['X', 'L', 'M', 'H'],
  IR: ['X', 'L', 'M', 'H'],
  AR: ['X', 'L', 'M', 'H'],
  MAV: ['X', 'N', 'A', 'L', 'P'],
  MAC: ['X', 'L', 'H'],
  MPR: ['X', 'N', 'L', 'H'],
  MUI: ['X', 'N', 'R'],
  MS: ['X', 'U', 'C'],
  MC: ['X', 'N', 'L', 'H'],
  MI: ['X', 'N', 'L', 'H'],
  MA: ['X', 'N', 'L', 'H'],
};
const CVSS_BASE_KEY_SET = new Set<string>(CVSS_BASE_KEYS);

function cvssRoundup(value: number): number {
  const whole = Math.round(value * 100000);
  if (whole % 10000 === 0) return whole / 100000;
  return (Math.floor(whole / 10000) + 1) / 10;
}

function parseCvssVector(vector: string): Record<string, string> | null {
  const parts = vector.trim().toUpperCase().split('/');
  if (parts[0] !== 'CVSS:3.0' && parts[0] !== 'CVSS:3.1') return null;
  const metrics: Record<string, string> = {};
  for (const part of parts.slice(1)) {
    const idx = part.indexOf(':');
    if (idx === -1) return null;
    const key = part.slice(0, idx);
    const val = part.slice(idx + 1);
    if (key in metrics) return null;
    metrics[key] = val;
  }
  if (CVSS_BASE_KEYS.some((k) => !(k in metrics))) return null;
  const av = metrics['AV'] ?? '';
  const ac = metrics['AC'] ?? '';
  const pr = metrics['PR'] ?? '';
  const ui = metrics['UI'] ?? '';
  const scope = metrics['S'] ?? '';
  const c = metrics['C'] ?? '';
  const i = metrics['I'] ?? '';
  const a = metrics['A'] ?? '';
  if (
    !(av in CVSS_AV) ||
    !(ac in CVSS_AC) ||
    !(pr in CVSS_PR_U) ||
    !(ui in CVSS_UI) ||
    (scope !== 'U' && scope !== 'C') ||
    !(c in CVSS_CIA) ||
    !(i in CVSS_CIA) ||
    !(a in CVSS_CIA)
  ) {
    return null;
  }
  return metrics;
}

function cvssBaseScore(vector: string): number | null {
  const m = parseCvssVector(vector);
  if (!m) return null;
  const changed = m['S'] === 'C';
  const c = CVSS_CIA[m['C'] ?? ''] ?? 0;
  const i = CVSS_CIA[m['I'] ?? ''] ?? 0;
  const a = CVSS_CIA[m['A'] ?? ''] ?? 0;
  const iss = 1 - (1 - c) * (1 - i) * (1 - a);
  const impact = changed ? 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 : 6.42 * iss;
  const prMap = changed ? CVSS_PR_C : CVSS_PR_U;
  const exploitability =
    8.22 *
    (CVSS_AV[m['AV'] ?? ''] ?? 0) *
    (CVSS_AC[m['AC'] ?? ''] ?? 0) *
    (prMap[m['PR'] ?? ''] ?? 0) *
    (CVSS_UI[m['UI'] ?? ''] ?? 0);
  if (impact <= 0) return 0.0;
  if (changed) return cvssRoundup(Math.min(1.08 * (impact + exploitability), 10.0));
  return cvssRoundup(Math.min(impact + exploitability, 10.0));
}

function validateFindingTitle(raw: unknown): string {
  if (typeof raw !== 'string' || !raw.trim()) throw unprocessable('title must not be empty');
  return raw.trim();
}

function validateFindingSeverity(raw: unknown): Severity {
  if (typeof raw !== 'string') throw unprocessable(`invalid severity: ${String(raw)}`);
  const value = raw.trim().toLowerCase() as Severity;
  if (!FINDING_SEVERITIES.includes(value)) throw unprocessable(`invalid severity: ${raw}`);
  return value;
}

function validateFindingCvss(raw: unknown): number {
  if (typeof raw === 'boolean' || raw === null || raw === undefined || raw === '') {
    throw unprocessable('cvss must be a number between 0.0 and 10.0');
  }
  const value = Number(raw);
  if (!Number.isFinite(value)) throw unprocessable('cvss must be a finite number between 0.0 and 10.0');
  if (value < 0.0 || value > 10.0) throw unprocessable('cvss must be between 0.0 and 10.0');
  return roundHalfEvenOneDecimal(value);
}

function normalizeFindingVector(raw: unknown): string | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw !== 'string') throw unprocessable('cvssVector must be a valid CVSS v3.0 or v3.1 vector');
  const text = raw.trim().toUpperCase();
  if (!text) return null;
  const metrics = parseCvssVector(text);
  if (!metrics) throw unprocessable(`invalid cvssVector: ${raw}`);
  for (const [key, val] of Object.entries(metrics)) {
    if (CVSS_BASE_KEY_SET.has(key)) continue;
    const allowed = CVSS_OPTIONAL_METRICS[key];
    if (!allowed) throw unprocessable(`invalid cvssVector: unknown metric ${key}`);
    if (!allowed.includes(val)) throw unprocessable(`invalid cvssVector: invalid value ${val} for ${key}`);
  }
  return text;
}

function validateFindingOptionalText(field: string, raw: unknown): string | null {
  if (raw === null) return null;
  if (typeof raw !== 'string') throw unprocessable(`${field} must be a string`);
  return raw;
}

function normalizeFindingCwe(raw: unknown): string | null {
  if (raw === null || raw === undefined) return null;
  const text = String(raw).trim();
  if (!text) return null;
  const deduped = text.replace(/^CWE-CWE-/i, 'CWE-');
  const prefixed = /^CWE-(\d+)(?:$|\s*[:(,]|\s)/i.exec(deduped);
  if (prefixed?.[1]) return `CWE-${prefixed[1]}`;
  const bare = /^(\d+)$/.exec(deduped);
  if (bare?.[1]) return `CWE-${bare[1]}`;
  return text;
}

function normalizeFindingReferences(raw: unknown): string[] {
  const items = typeof raw === 'string' ? [raw] : Array.isArray(raw) ? raw : [];
  const out: string[] = [];
  for (const item of items) {
    const ref = item === null || item === undefined ? '' : String(item).trim();
    if (ref && !out.includes(ref)) out.push(ref);
    if (out.length >= MAX_REFERENCES) break;
  }
  return out;
}

function valuesEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((v, i) => valuesEqual(v, b[i]));
  }
  return false;
}

export function settingsValues(s: Session): SessionSettingsValues {
  return {
    name: s.name,
    client: s.client,
    kind: s.kind,
    source: s.source ?? '',
    scope: [...s.scope],
    targets: [...s.targets],
    exclusions: [...(s.exclusions ?? [])],
    serverId: s.serverId ?? '',
    proxyId: s.proxyId ?? '',
    vpnProfileId: s.vpnProfileId ?? '',
    servers: s.servers
      .filter((x) => x.role === 'pivot' || x.role === 'mobile')
      .map((x) => ({ serverId: x.serverId, role: x.role as 'pivot' | 'mobile' })),
    provider: s.provider ?? '',
    model: s.model ?? '',
    noiseProfile: s.noiseProfile,
    interceptionMode: s.interceptionMode,
    roe: s.roe ?? '',
    brief: s.brief ?? '',
  };
}

function defaultRunName(runs: Run[], session: Session | undefined, instruction?: string): string {
  const earlier = runs.filter((r) => r.sessionId === session?.id && r.kind !== 'planning').length;
  const text = instruction?.trim() || (earlier === 0 && session?.brief) || '';
  const words = text.normalize('NFC').split(/\s+/).filter(Boolean);
  const start = words.slice(0, 6).join(' ');
  const chars = Array.from(start);
  const long = chars.length > 48;
  const head = chars.slice(0, 48).join('');
  const space = head.lastIndexOf(' ');
  const kept = long ? (space > 0 && chars[48] !== ' ' ? head.slice(0, space) : head) : start;
  const short = kept.replace(/[ .,:;]+$/, '');
  if (!short) {
    const day = new Date().toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
    return `Run ${earlier + 1}, ${day}`;
  }
  return words.length > 6 || long ? `${short}...` : short;
}

function draftFromText(text: string): Partial<Session> {
  const url = /https?:\/\/[^\s<>()"'`]+/i.exec(text)?.[0];
  const ip = /\b\d{1,3}(?:\.\d{1,3}){3}\b/.exec(text)?.[0];
  const domain = /\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b/i.exec(text)?.[0];
  const host = url ? new URL(url).hostname : (domain ?? ip);
  if (!host) return {};
  const labels = host.split('.');
  const name = ip && host === ip ? `${ip} assessment` : `${(labels[labels.length - 2] ?? host).replace(/^./, (c) => c.toUpperCase())} assessment`;
  return {
    name,
    kind: 'network',
    scope: [host],
    targets: [url ?? (ip && host === ip ? ip : `https://${host}`)],
    brief: `Assess ${host} as described in the planning chat.`,
  };
}

function assistantReply(text: string): string {
  return `Acknowledged. Reprioritizing the run toward: ${text.trim()}. I'll steer web-exploit and auth-tester accordingly and surface any new findings here.`;
}

const PROVIDERS: ProviderCatalogEntry[] = [
  { id: 'openai', label: 'OpenAI', models: ['gpt-6.3-astra', 'gpt-6.2-sol', 'gpt-5.6'], needsKey: true },
  { id: 'anthropic', label: 'Anthropic', models: ['claude-fable-5-2', 'claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'], needsKey: true },
  { id: 'google', label: 'Google Gemini', models: ['gemini-4-neon', 'gemini-3.8-flash'], needsKey: true },
  { id: 'deepseek', label: 'DeepSeek', models: ['deepseek-v4-pro', 'deepseek-flash'], needsKey: true },
  { id: 'moonshot', label: 'Moonshot (Kimi)', models: ['kimi-k3.1-pro', 'kimi-k3'], needsKey: true },
  { id: 'qwen', label: 'Alibaba Qwen', models: ['qwen4-max', 'qwen3.8-max', 'qwen3.8-flash'], needsKey: true },
  {
    id: 'openrouter',
    label: 'OpenRouter',
    models: ['anthropic/claude-opus-5', 'deepseek/deepseek-v4-pro', 'deepseek/deepseek-v4.1-flash', 'moonshotai/kimi-k3'],
    needsKey: true,
  },
  { id: 'ollama', label: 'Ollama (local)', models: ['qwen3', 'llama3.3'], needsKey: false },
  { id: 'custom', label: 'Custom (OpenAI-compatible)', models: [], needsKey: true },
];

const FACTS: Record<string, Pick<AvailableModel, 'inputPrice' | 'outputPrice' | 'context' | 'input' | 'output'>> = {
  'gpt-6.3-astra': { inputPrice: 8, outputPrice: 40, context: 1050000, input: ['text', 'image', 'file', 'audio'], output: ['text'] },
  'gpt-6.2-sol': { inputPrice: 2, outputPrice: 10, context: 400000, input: ['text', 'image', 'file'], output: ['text'] },
  'gpt-5.6': { inputPrice: 5, outputPrice: 30, context: 400000, input: ['text', 'image', 'file'], output: ['text'] },
  'claude-opus-5-5': { inputPrice: 5, outputPrice: 25, context: 1000000, input: ['text', 'image', 'file'], output: ['text'] },
  'claude-haiku-5-5': { inputPrice: 0.1, outputPrice: 0.5, context: 200000, input: ['text', 'image', 'file'], output: ['text'] },
  'gemini-3.8-flash': { inputPrice: 0.3, outputPrice: 2.5, context: 1048576, input: ['text', 'image', 'file', 'audio', 'video'], output: ['text'] },
  'deepseek-v4-pro': { inputPrice: 0.66, outputPrice: 1.98, context: 128000, input: ['text'], output: ['text'] },
  'kimi-k3': { inputPrice: 3, outputPrice: 15, context: 262144, input: ['text', 'image', 'file', 'video'], output: ['text'] },
  'deepseek/deepseek-v4-pro': { inputPrice: 0.881, outputPrice: 1.508, context: 128000, input: ['text'], output: ['text'] },
  'gpt-4o-mini-transcribe': { inputPrice: null, outputPrice: null, context: null, input: ['audio'], output: ['text'] },
};

function describeModel(provider: string, providerLabel: string, model: string): AvailableModel {
  const facts = FACTS[model];
  return {
    provider,
    providerLabel,
    model,
    inputPrice: facts?.inputPrice ?? null,
    outputPrice: facts?.outputPrice ?? null,
    priceNote: model.includes('transcribe') || model === 'whisper-1' ? '$0.003 per minute' : null,
    context: facts?.context ?? null,
    maxOutput: null,
    input: facts?.input ?? null,
    output: facts?.output ?? null,
  };
}

const DEMO_URLS: Record<string, string> = {
  'file-op-shot': DEMO_SCREENSHOT,
  'file-agent-shot': DEMO_SCREENSHOT,
  'file-op-voice': DEMO_VOICE,
};

const HELPER_LABELS: Record<HelperTask, string> = {
  see_image: 'Images',
  read_file: 'Documents and PDFs',
  hear_audio: 'Voice and audio',
  watch_video: 'Video',
  speak: 'Read aloud',
  draw: 'Image generation',
};

const HELPER_NOUNS: Record<HelperTask, string> = {
  see_image: 'read images',
  read_file: 'read PDFs and documents',
  hear_audio: 'transcribe audio',
  watch_video: 'watch video',
  speak: 'read text aloud',
  draw: 'draw images',
};

const LOCAL_EMBEDDING: EmbeddingOption = {
  provider: 'local', providerLabel: 'Runs on this server', model: 'sentence-transformers/all-MiniLM-L6-v2',
  priceNote: 'free', dimension: 384,
};
const EMBEDDING_MODELS: EmbeddingOption[] = [
  { provider: 'openai', providerLabel: 'OpenAI', model: 'text-embedding-3-small', priceNote: '$0.02 per million tokens', context: 8191, dimension: 1536 },
  { provider: 'openai', providerLabel: 'OpenAI', model: 'text-embedding-3-large', priceNote: '$0.13 per million tokens', context: 8191, dimension: 3072 },
  { provider: 'google', providerLabel: 'Google Gemini', model: 'gemini-embedding-001', priceNote: '$0.15 per million tokens', context: 2048, dimension: 3072 },
];

const HELPER_MODELS: Record<HelperTask, { provider: string; model: string }[]> = {
  see_image: [
    { provider: 'anthropic', model: 'claude-haiku-5-5' },
    { provider: 'openai', model: 'gpt-5.6' },
    { provider: 'google', model: 'gemini-3.8-flash' },
  ],
  read_file: [
    { provider: 'anthropic', model: 'claude-haiku-5-5' },
    { provider: 'openai', model: 'gpt-5.6' },
    { provider: 'google', model: 'gemini-3.8-flash' },
  ],
  hear_audio: [
    { provider: 'openai', model: 'gpt-4o-mini-transcribe' },
    { provider: 'openai', model: 'whisper-1' },
    { provider: 'google', model: 'gemini-3.8-flash' },
  ],
  watch_video: [{ provider: 'google', model: 'gemini-3.8-flash' }],
  speak: [
    { provider: 'openai', model: 'gpt-4o-mini-tts' },
    { provider: 'google', model: 'gemini-3.8-flash-lite-tts' },
  ],
  draw: [{ provider: 'openai', model: 'gpt-image-1' }],
};

const NATIVE: Record<string, HelperTask[]> = {
  anthropic: ['see_image', 'read_file'],
  openai: ['see_image', 'read_file'],
  google: ['see_image', 'read_file', 'hear_audio', 'watch_video'],
};

function kindOf(type: string): AttachmentKind {
  if (/^image\/(png|jpeg|gif|webp)$/.test(type)) return 'image';
  if (type.startsWith('audio/')) return 'audio';
  if (type.startsWith('video/')) return 'video';
  return 'file';
}

function dataUrlBlob(url: string): Blob {
  const [head, body] = url.split(',');
  const type = /data:([^;]+)/.exec(head ?? '')?.[1] ?? 'application/octet-stream';
  const bin = atob(body ?? '');
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

const DEFAULT_SETTINGS: Settings = {
  llm: { provider: 'moonshot', model: 'kimi-k3', apiKey: '', apiBase: '', reasoningEffort: 'high' },
  execution: { backend: 'local-docker', dockerImage: 'ghcr.io/martian56/redcell-kali:latest', mobileDockerImage: 'ghcr.io/martian56/redcell-mobile:latest', sshHost: '', sshUser: 'root', learnFromRuns: true, autoCompact: true, compactAtPercent: 80, agentTokenCap: 0 },
  scope: { allowPrivateTargets: false, requestsPerSecond: 10 },
  proxy: { enabled: false, url: '', rotation: 'off' },
  report: { companyName: 'REDCELL', classification: 'CONFIDENTIAL', contact: '', logoDataUrl: undefined },
  notifications: {
    runFinished: true,
    runFailed: true,
    criticalFindings: true,
    reportReady: true,
    infra: false,
    operatorQuestions: true,
    updates: true,
  },
};

function skillDoc(name: string, description: string, kinds: SessionKind[], keywords: string[], body: string): string {
  return `---\nname: ${name}\ndescription: ${description}\nkinds: [${kinds.join(', ')}]\nkeywords: [${keywords.join(', ')}]\n---\n\n${body}\n`;
}

function builtinSkill(name: string, description: string, kinds: SessionKind[], keywords: string[], body: string): SkillDetail {
  return {
    name,
    description,
    kinds,
    keywords,
    source: 'builtin',
    enabled: true,
    overridesBuiltin: false,
    customized: false,
    tools: [],
    publicTargetsOnly: false,
    body: skillDoc(name, description, kinds, keywords, body),
  };
}

const BUILTIN_SKILLS: SkillDetail[] = [
  builtinSkill(
    'SQL injection testing',
    'Test request parameters and forms for SQL injection, conservatively and in scope.',
    ['network', 'general'],
    ['sql injection', 'sqli', 'login form', 'query parameter'],
    'Use this when an endpoint takes input that may reach a database. Confirm with boolean and time based probes before any extraction.',
  ),
  builtinSkill(
    'Cross-site scripting testing',
    'Find reflected, stored and DOM XSS with harmless proof payloads.',
    ['network', 'general'],
    ['xss', 'cross-site scripting', 'reflected', 'stored'],
    'Map every place user input is echoed back, then prove execution with a benign marker payload.',
  ),
  builtinSkill(
    'SMB and Windows service enumeration',
    'Enumerate SMB shares, users and Windows services on in-scope hosts.',
    ['network'],
    ['smb', 'windows', 'shares', 'netbios'],
    'List shares with a null session first, then with any credentials already in loot.',
  ),
  builtinSkill(
    'Passive OSINT and subdomain enumeration',
    'Collect subdomains and public footprint without touching the target.',
    ['osint', 'general'],
    ['osint', 'subdomain', 'dns', 'certificate transparency'],
    'Start from certificate transparency logs and passive DNS, then deduplicate and resolve.',
  ),
];

function parseSkillDoc(name: string, text: string): SkillDetail {
  const match = /^---\s*\n([\s\S]*?)\n---\s*\n?([\s\S]*)$/.exec(text.replace(/\r\n?/g, '\n'));
  if (!match) throw new Error('422 playbook must start with a frontmatter block between --- lines');
  const fields: Record<string, string> = {};
  for (const line of (match[1] ?? '').split('\n')) {
    const at = line.indexOf(':');
    if (at > 0) fields[line.slice(0, at).trim().toLowerCase()] = line.slice(at + 1).trim();
  }
  const list = (raw?: string) =>
    (raw ?? '').replace(/^\[|\]$/g, '').split(',').map((v) => v.trim().toLowerCase()).filter(Boolean);
  const finalName = fields.name || name;
  if (finalName.toLowerCase() !== name.toLowerCase()) throw new Error('422 name in the frontmatter does not match');
  if (!fields.description) throw new Error('422 frontmatter is missing a description');
  if (!(match[2] ?? '').trim()) throw new Error('422 playbook body after the frontmatter is empty');
  return {
    name: finalName,
    description: fields.description,
    kinds: list(fields.kinds) as SessionKind[],
    keywords: list(fields.keywords),
    source: 'custom',
    enabled: true,
    overridesBuiltin: false,
    customized: true,
    tools: list(fields.tools),
    publicTargetsOnly: ['true', 'yes', '1', 'on'].includes((fields.public_targets_only ?? '').toLowerCase()),
    body: text,
  };
}

function skillSummary(skill: SkillDetail): Skill {
  const { tools: _tools, publicTargetsOnly: _publicTargetsOnly, body: _body, ...summary } = skill;
  return summary;
}

const MOCK_COMMIT = '0123456789abcdef0123456789abcdef01234567';

const skillSlug = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

function mockPluginSource(text: string): string {
  const raw = text.trim();
  const match =
    /^([A-Za-z\d][A-Za-z\d-]{0,38})\/([\w.-]{1,100})(?:@(.+))?$/.exec(raw) ??
    /^(?:https:\/\/)?(?:www\.)?github\.com\/([A-Za-z\d][A-Za-z\d-]{0,38})\/([\w.-]{1,100})(?:\/tree\/(.+?))?\/?$/.exec(raw);
  if (!match) throw new Error('422 Enter a GitHub repository as owner/repo');
  const [, owner, rawRepo = '', ref] = match;
  const repo = rawRepo.replace(/\.git$/, '');
  if (['', '.', '..'].includes(repo)) throw new Error('422 That repository name is not valid.');
  if (ref !== undefined && (!/^\w[\w./+-]{0,199}$/.test(ref) || /\.\.|\/\/|\/$/.test(ref))) {
    throw new Error('422 That branch, tag or commit name is not valid.');
  }
  return `${owner}/${repo}${ref ? `@${ref}` : ''}`;
}

const MOCK_ENTRIES: PluginEntry[] = [
  { name: 'web-kit', description: 'Notes for web applications.', source: '', folder: '', note: '' },
  { name: 'network-kit', description: 'Notes for internal networks.', source: '', folder: '', note: '' },
  { name: 'cloud-kit', description: 'Notes for cloud accounts.', source: 'acme/cloud-kit@v1', folder: './plugins/cloud', note: '' },
  {
    name: 'package-kit', description: '', source: '', folder: '',
    note: 'not kept in a GitHub repository, so it cannot be previewed here',
  },
];

function mockPluginPreview(input: PluginInput, rows: SkillRows): PluginPreview {
  const source = 'file' in input ? `zip:${input.file.name}` : mockPluginSource(input.source);
  const skill = (name: string, description: string, text: string) => {
    const body = `---\nname: ${name}\ndescription: ${description}\n---\n\n${text}\n`;
    const taken = [...rows.values()].find((row) => skillSlug(row.name) === skillSlug(name));
    const owner = taken?.pluginId ? 'another plugin' : 'a custom playbook';
    return {
      name, description, body, path: `skills/${name}/SKILL.md`, kind: 'skill' as const, size: body.length,
      valid: true, collides: !!taken, reason: taken ? `${owner} already has this name` : null, extraFiles: 0,
    };
  };
  const base = {
    version: '1.0.0', author: 'martian56', license: 'MIT', homepage: '', source, commit: MOCK_COMMIT, installedId: null,
    entry: '', entries: [], leftOut: [],
  };
  if (/marketplace/i.test(source)) {
    const listed = { ...base, entries: MOCK_ENTRIES, format: 'Codex marketplace', name: 'lab-marketplace', description: '' };
    const choice = input.plugin;
    if (!choice) return { ...listed, version: '', author: '', license: '', skills: [] };
    const entry = MOCK_ENTRIES.find((e) => e.name === choice && !e.source);
    if (!entry) throw new Error(`422 the repository does not list a plugin named ${choice}`);
    return {
      ...listed,
      name: entry.name,
      description: entry.description,
      format: 'Codex plugin',
      entry: entry.name,
      leftOut: [{ kind: 'hooks', count: 3 }, { kind: 'mcp', count: 2 }, { kind: 'scripts', count: 7 }],
      skills: [
        skill(`${entry.name}-notes`, entry.description, 'Start with the smallest check.'),
        { ...skill(`${entry.name}-triage`, 'Sort the findings.', 'Rank each finding.'), kind: 'command', path: 'commands/triage.md' },
      ],
    };
  }
  return {
    ...base,
    name: 'redcell-skills',
    description: 'Extra playbooks for web and network testing.',
    format: 'REDCELL plugin',
    skills: [
      skill('graphql-testing', 'Check GraphQL endpoints for introspection and missing access checks.', 'Ask for the schema first, then test each query as another user.'),
      skill('jwt-testing', 'Check how an application signs and verifies tokens.', 'Decode the token, then try an unsigned one.'),
      {
        ...skill('sql-injection-testing', 'Test parameters for SQL injection.', 'Compare true and false conditions.'),
        collides: true, reason: 'a built-in playbook already has this name',
      },
    ],
  };
}

type SkillRows = Map<string, { name: string; body: string | null; enabled: boolean; pluginId?: string }>;

function createPluginsMock(plugins: Map<string, PluginDetail>, rows: SkillRows): ApiClient['plugins'] {
  let lastId = 0;
  const find = (id: string): PluginDetail => {
    const plugin = plugins.get(id);
    if (!plugin) throw new Error(`404 plugin ${id} not found`);
    const skills = plugin.skills
      .filter((k) => rows.has(k.name))
      .map((k) => ({ ...k, enabled: rows.get(k.name)?.enabled ?? true }));
    return { ...structuredClone(plugin), skills, skillCount: skills.length };
  };
  return {
    list: async () => { await delay(); return [...plugins.keys()].map(find); },
    get: async (id) => { await delay(); return find(id); },
    preview: async (input) => {
      await delay();
      const preview = mockPluginPreview(input, rows);
      return { ...preview, installedId: [...plugins.values()].find((p) => p.name === preview.name)?.id ?? null };
    },
    install: async (input, commit, names) => {
      await delay();
      const {
        skills, installedId: _installedId, format: _format, entries: _entries, leftOut: _leftOut, ...preview
      } = mockPluginPreview(input, rows);
      if ([...plugins.values()].some((p) => p.name === preview.name)) throw new Error('409 plugin already installed');
      const chosen = skills.filter((k) => names.includes(k.name) && !k.reason);
      if (!chosen.length) throw new Error('422 none of the chosen skills can be installed');
      const now = new Date().toISOString();
      const id = `plg-${++lastId}`;
      for (const k of chosen) rows.set(k.name, { name: k.name, body: k.body, enabled: true, pluginId: id });
      plugins.set(id, {
        ...preview, id, commit, enabled: false, updatable: !preview.source.startsWith('zip:'),
        skillCount: chosen.length, installedAt: now, updatedAt: now,
        skills: chosen.map((k) => ({ name: k.name, description: k.description, enabled: true, edited: false })),
      });
      return {
        plugin: find(id),
        installed: chosen.map((k) => k.name),
        skipped: skills
          .filter((k) => names.includes(k.name) && k.reason)
          .map((k) => ({ name: k.name, reason: k.reason ?? '' })),
      };
    },
    setEnabled: async (id, enabled) => {
      await delay();
      find(id);
      plugins.get(id)!.enabled = enabled;
      return find(id);
    },
    update: async (id, input) => {
      await delay();
      const plugin = find(id);
      return {
        applied: input.apply, currentCommit: plugin.commit, commit: plugin.commit, version: plugin.version,
        added: [], available: [], changed: [], removed: [], kept: [], skipped: [], plugin,
      };
    },
    remove: async (id) => {
      await delay();
      find(id);
      for (const [key, row] of rows) if (row.pluginId === id) rows.delete(key);
      plugins.delete(id);
    },
  };
}

function createSkillsMock(plugins: Map<string, PluginDetail>, rows: SkillRows): ApiClient['skills'] {
  const builtinKeys = new Set(BUILTIN_SKILLS.map((s) => s.name.toLowerCase()));

  const effective = (): SkillDetail[] => {
    const byKey = new Map(BUILTIN_SKILLS.map((s) => [s.name.toLowerCase(), structuredClone(s)]));
    for (const [key, row] of rows) {
      let skill: SkillDetail | undefined;
      if (row.body) {
        skill = { ...parseSkillDoc(row.name, row.body), overridesBuiltin: builtinKeys.has(key) };
      } else {
        const current = byKey.get(key);
        skill = current ? { ...current } : undefined;
      }
      if (!skill) continue;
      const plugin = row.pluginId ? plugins.get(row.pluginId) : undefined;
      byKey.set(key, {
        ...skill,
        enabled: row.enabled && (plugin?.enabled ?? true),
        customized: true,
        ...(plugin ? { source: 'plugin', pluginId: plugin.id, pluginName: plugin.name, pluginEnabled: plugin.enabled } : {}),
      });
    }
    return [...byKey.values()].sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
  };

  const find = (name: string): SkillDetail => {
    const skill = effective().find((s) => s.name.toLowerCase() === name.toLowerCase());
    if (!skill) throw new Error(`404 skill ${name} not found`);
    return skill;
  };

  return {
    list: async () => {
      await delay();
      return effective().map(skillSummary);
    },
    get: async (name) => {
      await delay();
      return find(name);
    },
    save: async (name, body) => {
      await delay();
      const parsed = parseSkillDoc(name, body);
      const key = parsed.name.toLowerCase();
      const skills = effective();
      const slug = skillSlug(parsed.name);
      const owner = skills.find((s) => skillSlug(s.name) === slug);
      if (owner && !skills.some((s) => s.name.toLowerCase() === key)) {
        const detail = `The playbook ${owner.name} already uses the command /${slug}. Choose another name.`;
        throw Object.assign(new Error('409 Conflict'), { status: 409, detail });
      }
      rows.set(key, { ...rows.get(key), name: parsed.name, body, enabled: rows.get(key)?.enabled ?? true });
      return find(parsed.name);
    },
    setEnabled: async (name, enabled) => {
      await delay();
      const skill = find(name);
      const key = skill.name.toLowerCase();
      const row = rows.get(key);
      if (row?.body) row.enabled = enabled;
      else if (enabled) rows.delete(key);
      else rows.set(key, { name: skill.name, body: null, enabled: false });
      return find(skill.name);
    },
    remove: async (name) => {
      await delay();
      if (!rows.delete(name.toLowerCase())) throw new Error(`404 skill ${name} has no custom playbook or override`);
    },
  };
}

export function createMockClient(): ApiClient {
  const mockPlugins = new Map<string, PluginDetail>();
  const mockSkillRows: SkillRows = new Map();
  const db = makeFixtures();
  let settings = structuredClone(DEFAULT_SETTINGS);
  const context = createContextMock({
    base: Date.now(), runs: () => db.runs, findings: db.findings, settings: () => settings, delay,
  });
  let mockKeys: string[] = [settings.llm.provider, 'openai'];
  const objectUrls = new Map<string, string>();
  let browserLoginId = 1;
  const endedBrowserLogins = new Set<number>();
  const browserOwners = new Map<string, 'operator' | 'agent'>();
  const browserHolders = new Map<string, string>();
  const browserHolderLogins = new Map<string, number>();
  const browserClaimLogins = new Map<string, number>();
  const browserRevs = new Map<string, number>();
  const releasedBrowserClaims = new Set<string>();
  const browserSubs = new Map<string, Set<(state: BrowserOwnerState) => void>>();
  const nextBrowserRev = (sessionId: string): number => {
    const next = (browserRevs.get(sessionId) ?? 0) + 1;
    browserRevs.set(sessionId, next);
    return next;
  };
  const browserState = (sessionId: string): BrowserOwnerState => ({
    owner: browserOwners.get(sessionId) ?? 'agent',
    claim: browserHolders.get(sessionId) ?? null,
    rev: browserRevs.get(sessionId) ?? 0,
  });
  const emitBrowserOwner = (sessionId: string) => {
    const state = browserState(sessionId);
    browserSubs.get(sessionId)?.forEach((cb) => cb({ ...state }));
  };
  const providerLabel = (id: string) => PROVIDERS.find((p) => p.id === id)?.label ?? id;
  const helperStatus = (main?: { runId?: string; provider?: string; model?: string }): HelperStatus[] => {
    const run = main?.runId ? db.runs.find((r) => r.id === main.runId) : undefined;
    const model = main?.model ?? run?.model ?? settings.llm.model;
    const provider = main?.provider ?? PROVIDERS.find((p) => p.models.includes(model))?.id ?? settings.llm.provider;
    return (Object.keys(HELPER_LABELS) as HelperTask[]).map((task) => {
      const options: AvailableModel[] = HELPER_MODELS[task]
        .filter((m) => mockKeys.includes(m.provider))
        .map((m) => describeModel(m.provider, providerLabel(m.provider), m.model));
      const configured = settings.llm.helpers?.[task] ?? null;
      const base = { task, label: HELPER_LABELS[task], configured, options, mainUnknown: false };
      if (configured?.main) {
        return { ...base, effective: { provider, model }, native: true, available: true, reason: `Sent to ${model} itself, as chosen in Settings.`, enableWith: [] };
      }
      if (configured && mockKeys.includes(configured.provider)) {
        return { ...base, effective: configured, native: false, available: true, reason: `Chosen in Settings: ${configured.model}.`, enableWith: [] };
      }
      if (NATIVE[provider]?.includes(task)) {
        return { ...base, effective: { provider, model }, native: true, available: true, reason: `${model} handles this itself.`, enableWith: [] };
      }
      const best = options[0];
      if (best) {
        return { ...base, effective: { provider: best.provider, model: best.model }, native: false, available: true, reason: `Automatic: ${best.model}, the cheapest capable model on ${providerLabel(best.provider)}.`, enableWith: [] };
      }
      const enableWith = [...new Set(HELPER_MODELS[task].map((m) => providerLabel(m.provider)))];
      return {
        ...base,
        effective: null,
        native: false,
        available: false,
        reason: `No model you have a key for can ${HELPER_NOUNS[task]}. A key for ${enableWith.join(' or ')} would enable it.`,
        enableWith,
      };
    });
  };
  const embeddingStatus = (): EmbeddingStatus => {
    const configured = settings.llm.embedding ?? { mode: 'automatic' as const };
    const chosen = configured.mode === 'provider'
      ? EMBEDDING_MODELS.find((m) => m.provider === configured.provider && m.model === configured.model)
      : undefined;
    const available = !chosen || mockKeys.includes(chosen.provider);
    return {
      configured, effective: chosen ?? LOCAL_EMBEDDING, local: LOCAL_EMBEDDING, available,
      reason: available ? '' : `${chosen?.model} has no API key`,
      options: EMBEDDING_MODELS.filter((m) => mockKeys.includes(m.provider)),
    };
  };
  let mockNgrok = false;
  const knowledge = mockKnowledge();
  const mockDismissed: string[] = [];
  const chatSubs = new Map<string, Set<(m: ChatMessage) => void>>();
  const chatProducers = new Map<string, () => void>();
  const now = () => new Date().toISOString();
  let counter = 1000;
  const nid = (prefix: string) => `${prefix}-${++counter}`;
  const findingHistory: FindingHistoryEntry[] = [];
  let currentActor = 'admin';

  const AUDIT_FIELD_KEYS: Record<string, string> = { cvssVector: 'cvss_vector' };

  const evidenceOf = (findingId: string): EvidenceEntry[] => {
    const finding = db.findings.find((f) => f.id === findingId);
    if (!finding) throw notFound(`finding ${findingId} not found`);
    return db.proxy
      .filter((entry) => entry.findingId === findingId)
      .map(({ length: _length, ...entry }) => ({ ...entry, findingTitle: finding.title }));
  };

  const recordFindingHistory = (
    finding: Finding,
    action: FindingHistoryAction,
    actor: string,
    changes: Record<string, FindingFieldChange>,
  ) => {
    const normalizedChanges: Record<string, FindingFieldChange> = {};
    for (const [key, value] of Object.entries(changes)) {
      normalizedChanges[AUDIT_FIELD_KEYS[key] ?? key] = structuredClone(value);
    }
    findingHistory.push({
      id: nid('fh'),
      findingId: finding.id,
      sessionId: finding.sessionId,
      action,
      actor,
      changes: normalizedChanges,
      createdAt: new Date().toISOString(),
    });
  };

  const coverageRows = (sessionId: string): CoverageHostEntry[] =>
    db.hosts
      .filter((host) => host.sessionId === sessionId)
      .map((host) => {
        const entries = db.coverage.filter((entry) => entry.hostId === host.id);
        return {
          hostId: host.id,
          host: host.host,
          ip: host.ip,
          tools: entries.map((entry) => entry.tool),
          hits: entries.reduce((sum, entry) => sum + entry.hits, 0),
          lastTested: entries.map((entry) => entry.lastTested).sort().at(-1),
          tested: entries.length > 0,
        };
      });

  const eventTemplates: Array<Pick<EventMsg, 'source' | 'type' | 'text'>> = [
    { source: 'web-exploit', type: 'tool', text: 'sqlmap -u ".../search?q=1" --batch --dump' },
    { source: 'recon', type: 'net', text: 'httpx: 12 new endpoints discovered' },
    { source: 'auth-tester', type: 'tool', text: 'jwt_tool: testing alg=none bypass' },
    { source: 'idor-hunter', type: 'net', text: 'enumerating /api/v2/orders/{id}' },
    { source: 'web-exploit', type: 'finding', text: 'candidate: reflected XSS in /search echo' },
    { source: 'orchestrator', type: 'steer', text: 'reprioritizing: focus on auth surface' },
    { source: 'listener', type: 'net', text: 'heartbeat from session #3 (10.0.3.9)' },
  ];

  const seededRuns = new Set(db.runs.map((r) => r.id));
  const eventLogs = new Map<string, EventMsg[]>();

  const eventLog = (runId: string): EventMsg[] => {
    const known = eventLogs.get(runId);
    if (known) return known;
    const newest = Date.now();
    const log = Array.from({ length: seededRuns.has(runId) ? 200 : eventTemplates.length }, (_, i): EventMsg => {
      const tpl = eventTemplates[i % eventTemplates.length]!;
      return { ...tpl, id: nid('ev'), ts: new Date(newest - i * 5000).toISOString(), runId };
    });
    eventLogs.set(runId, log);
    return log;
  };

  const eventSubs = new Map<string, Set<(e: EventMsg) => void>>();
  const eventTimers = new Map<string, ReturnType<typeof setInterval>>();

  const logEvent = (e: EventMsg) => {
    const log = eventLog(e.runId);
    if (!log.some((x) => x.id === e.id)) log.unshift(e);
  };

  const requireSession = (id: string): Session => {
    const found = db.sessions.find((e) => e.id === id);
    if (!found) throw notFound('session not found');
    return found;
  };

  const latestRunStatus = (sessionId: string): RunStatus | null => {
    const runs = db.runs
      .filter((r) => r.sessionId === sessionId && r.kind !== 'planning')
      .sort((a, b) => b.startedAt.localeCompare(a.startedAt) || b.id.localeCompare(a.id));
    const live = (['running', 'queued', 'paused'] as const).find((status) => runs.some((r) => r.status === status));
    return live ?? runs[0]?.status ?? null;
  };

  const sessionView = (session: Session): Session => {
    const severityCounts: Record<Severity, number> = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
    let findingsCount = 0;
    for (const f of db.findings) {
      if (f.sessionId !== session.id || CLOSED_FINDING_STATUSES.has(f.status)) continue;
      findingsCount += 1;
      severityCounts[f.severity] = (severityCounts[f.severity] ?? 0) + 1;
    }
    return structuredClone({ ...session, findingsCount, severityCounts, runStatus: latestRunStatus(session.id) });
  };

  const requireVpn = (id: string): VpnProfile => {
    const found = db.vpnProfiles.find((p) => p.id === id);
    if (!found) throw Object.assign(new Error('404 VPN profile not found'), { status: 404 });
    return found;
  };

  const refuseWhileUsed = (used: number, noun: string, other = noun) => {
    if (used) {
      throw Object.assign(new Error('409 Conflict'), {
        status: 409,
        detail: `${used} ${used === 1 ? 'session uses' : 'sessions use'} this ${noun}. Pick another ${other} for them first.`,
      });
    }
  };

  const vpnView = (p: VpnProfile): VpnProfile =>
    structuredClone({
      ...p,
      sessions: db.sessions.filter((s) => s.vpnProfileId === p.id).length,
      connectedSessions: db.sessions
        .filter((s) => s.vpnState?.profileId === p.id && s.vpnState.status === 'connected')
        .map((s) => ({ id: s.id, name: s.name, tunnelIp: s.vpnState?.tunnelIp, routes: s.vpnState?.routes ?? [] })),
    });

  const checkEgress = (kind: SessionKind, proxyId?: string, vpnProfileId?: string) => {
    const reject = (detail: string) => {
      throw Object.assign(new Error('422 Unprocessable Entity'), { status: 422, detail });
    };
    if (proxyId && vpnProfileId) {
      reject(
        "Choose either an egress proxy or a VPN, not both. A VPN already carries the session's traffic, so a proxy on top of it would not be used.",
      );
    }
    if (vpnProfileId && kind === 'mobile') reject('A VPN is not available for mobile sessions.');
    if (vpnProfileId && !db.vpnProfiles.some((p) => p.id === vpnProfileId)) reject('That VPN profile does not exist.');
  };

  const checkProxy = (id?: string | null) => {
    if (id && !db.proxies.some((p) => p.id === id)) throw unprocessable(`There is no proxy with id ${id}.`);
  };

  const checkServer = (id: string) => {
    if (!db.servers.some((x) => x.id === id)) throw unprocessable(`There is no server with id ${id}.`);
  };

  let qi = 0;
  const QUESTIONS: Array<{ text: string; options: string[] }> = [
    {
      text: 'web-01 is SSH-reachable with creds recovered from loot. Pivot to the internal 10.0.0.0/16 network?',
      options: ['Yes, pivot', 'Stay external', 'Ask me later'],
    },
    {
      text: 'The SQLi on /api/v2/search can dump the full users table (1284 rows). Proceed with the dump?',
      options: ['Dump users', 'Prove it with 1 row', 'Skip'],
    },
    {
      text: 'Found an admin panel at /admin behind basic auth. Try the recovered credentials there?',
      options: ['Yes', 'No'],
    },
  ];
  const mkQuestion = (runId: string): ChatMessage => {
    const q = QUESTIONS[qi % QUESTIONS.length]!;
    qi += 1;
    return { id: nid('msg'), runId, role: 'assistant', text: q.text, options: q.options, ts: now() };
  };

  const markWaiting = (msg: ChatMessage) => {
    const run = db.runs.find((r) => r.id === msg.runId);
    if (!run || !LIVE_RUN_STATUSES.includes(run.status)) return;
    run.waitingForOperator = { messageId: msg.id, askedAt: msg.ts, question: msg.text };
    const session = db.sessions.find((s) => s.id === run.sessionId);
    if (session) {
      session.waitingRunId = run.id;
      session.waitingForOperator = run.waitingForOperator;
    }
  };

  const clearWaiting = (runId: string) => {
    const run = db.runs.find((r) => r.id === runId);
    if (!run) return;
    run.waitingForOperator = null;
    const session = db.sessions.find((s) => s.id === run.sessionId);
    if (session?.waitingRunId === runId) {
      session.waitingRunId = null;
      session.waitingForOperator = null;
    }
  };

  const pendingStart = new Set<string>();

  const postAssistant = (runId: string, text: string, card?: ChatCard) => {
    const msg: ChatMessage = { id: nid('msg'), runId, role: 'assistant', text, ts: now(), ...(card ? { card } : {}) };
    db.chat.push(msg);
    chatSubs.get(runId)?.forEach((cb) => cb(structuredClone(msg)));
    return msg;
  };

  const planningSession = (runId: string): Session | undefined => {
    const run = db.runs.find((r) => r.id === runId);
    if (!run || run.kind !== 'planning' || run.status !== 'planning') return undefined;
    const session = db.sessions.find((s) => s.id === run.sessionId);
    return session?.status === 'planning' ? session : undefined;
  };

  const startProblem = (session: Session): string | null => {
    const needsTargets = session.kind === 'network' || session.kind === 'general';
    if (needsTargets && (!session.scope.length || !session.targets.length)) {
      return 'Add at least one scope entry, so the run knows where it may go. Add at least one target.';
    }
    if (session.kind === 'code' && !session.source) return 'Add the repository URL or folder to review.';
    return null;
  };

  const beginRun = (session: Session) => {
    const planning = db.runs.find((r) => r.sessionId === session.id && r.kind === 'planning');
    if (planning) planning.status = 'completed';
    if (planning) pendingStart.delete(planning.id);
    const run: Run = {
      id: nid('run'),
      sessionId: session.id,
      name: defaultRunName(db.runs, session),
      kind: 'engagement',
      status: 'running',
      phase: 'Reconnaissance',
      startedAt: now(),
      elapsedSec: 0,
      activeSince: now(),
      tokens: 0,
      costUsd: 0,
      model: session.model || settings.llm.model,
    };
    db.runs.unshift(run);
    session.status = 'active';
    session.activeRunId = run.id;
    if (planning) {
      while (deliverQueued(planning.id, run.id)) continue;
    }
    return { session, run };
  };

  const waitingMessages: ChatMessage[] = [];
  const answering = new Map<string, { timer: ReturnType<typeof setTimeout>; messageId?: string; begunLive: boolean }>();
  const unanswered = new Map<string, ChatMessage[]>();

  const deliverQueued = (runId: string, toRun = runId): boolean => {
    const at = waitingMessages.findIndex((m) => m.runId === runId);
    if (at < 0) return false;
    const { queued: _queued, ...waiting } = waitingMessages.splice(at, 1)[0]!;
    const msg: ChatMessage = { ...waiting, runId: toRun, ts: now() };
    db.chat.push(msg);
    chatSubs.get(toRun)?.forEach((cb) => cb(structuredClone(msg)));
    if (planningSession(toRun)) planReply(toRun, msg);
    else runReply(msg);
    return true;
  };

  const answerLater = (runId: string, messageId: string | undefined, ms: number, answer: () => void) => {
    const timer = setTimeout(() => {
      answer();
      answering.delete(runId);
      answerNext(runId);
    }, ms);
    answering.set(runId, { timer, messageId, begunLive: isLive(runId) });
  };

  const answerNext = (runId: string) => {
    const msg = unanswered.get(runId)?.shift();
    if (msg) runReply(msg);
    else deliverQueued(runId);
  };

  const isLive = (runId: string) => {
    const status = db.runs.find((r) => r.id === runId)?.status;
    return status === 'running' || status === 'queued' || status === 'paused';
  };

  const replyInProgress = (runId: string) => {
    const reply = answering.get(runId);
    return reply && !(reply.begunLive && isLive(runId)) ? reply : undefined;
  };

  const stopAnswer = (runId: string, next: (runId: string) => void = answerNext): boolean => {
    const reply = replyInProgress(runId);
    if (!reply) return false;
    clearTimeout(reply.timer);
    answering.delete(runId);
    postAssistant(runId, 'Stopped.', { type: 'stopped' });
    next(runId);
    return true;
  };

  const runReply = (msg: ChatMessage) => {
    const { runId } = msg;
    if (answering.has(runId)) unanswered.set(runId, [...(unanswered.get(runId) ?? []), msg]);
    else answerLater(runId, msg.id, 950, () => void postAssistant(runId, assistantReply(msg.text)));
  };

  const planReply = (runId: string, msg?: ChatMessage) => {
    const text = msg?.text ?? '';
    answerLater(runId, msg?.id, 900, () => {
      const session = planningSession(runId);
      if (!session) return;
      if (/\bstart\b/i.test(text) && !startProblem(session)) {
        pendingStart.add(runId);
        postAssistant(runId, '', {
          type: 'start',
          summary: `Start the run against ${session.targets.join(', ') || session.name} with these settings.`,
          values: settingsValues(session),
        });
        return;
      }
      const before = settingsValues(session);
      const found = draftFromText(text);
      if (!Object.keys(found).length) {
        postAssistant(runId, 'Tell me the target, a URL, host, IP or repository, and I will draft the settings.');
        return;
      }
      Object.assign(session, found);
      const after = settingsValues(session);
      const changed = (Object.keys(after) as (keyof SessionSettingsValues)[]).filter(
        (k) => JSON.stringify(after[k]) !== JSON.stringify(before[k]),
      );
      const hadCard = db.chat.some((m) => m.runId === runId && m.card?.type === 'settings');
      postAssistant(runId, 'I looked at the target and drafted the settings. Change anything below, or start the run when it looks right.');
      postAssistant(runId, '', { type: 'settings', values: after, changed: hadCard ? changed : [] });
    });
  };

  return {
    auth: {
      async firstRun() {
        await delay();
        return { needsSetup: false, adminPasswordHint: 'rc_7f3a.k9Qm.2Xv0' };
      },
      async login(username) {
        await delay(220);
        currentActor = username;
        browserLoginId += 1;
        return { id: 'u-1', username, role: 'admin' };
      },
      async me() {
        await delay();
        return { id: 'u-1', username: currentActor, role: 'admin' };
      },
      async logout() {
        await delay();
        const endedLogin = browserLoginId;
        endedBrowserLogins.add(endedLogin);
        for (const [sessionId, owner] of browserOwners.entries()) {
          if (owner !== 'operator') continue;
          if (browserHolderLogins.get(sessionId) !== endedLogin) continue;
          const holder = browserHolders.get(sessionId);
          if (holder) releasedBrowserClaims.add(`${sessionId}:${holder}`);
          browserOwners.set(sessionId, 'agent');
          browserHolders.delete(sessionId);
          browserHolderLogins.delete(sessionId);
          nextBrowserRev(sessionId);
          emitBrowserOwner(sessionId);
        }
      },
    },

    sessions: {
      async list() {
        await delay();
        return db.sessions.map(sessionView);
      },
      async get(id) {
        await delay();
        return sessionView(requireSession(id));
      },
      async create(input) {
        await delay(200);
        checkEgress(input.kind ?? 'network', input.proxyId, input.vpnProfileId);
        checkProxy(input.proxyId);
        if (input.serverId) checkServer(input.serverId);
        for (const extra of input.servers ?? []) checkServer(extra.serverId);
        const session: Session = {
          id: nid('ses'),
          name: input.name,
          client: input.client,
          kind: input.kind ?? 'network',
          source: input.source,
          scope: input.scope,
          targets: input.targets,
          exclusions: [...(input.exclusions ?? [])],
          roe: input.roe,
          brief: input.brief,
          status: 'active',
          createdAt: now(),
          serverId: input.serverId,
          proxyId: input.proxyId,
          vpnProfileId: input.vpnProfileId,
          provider: input.provider,
          model: input.model,
          noiseProfile: input.noiseProfile ?? 'balanced',
          servers: [
            ...(input.serverId ? [{ serverId: input.serverId, role: 'execution' as const }] : []),
            ...(input.servers ?? []),
          ],
          interceptionMode: input.interceptionMode ?? 'autonomous',
          findingsCount: 0,
          severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
        };
        db.sessions.unshift(session);
        return sessionView(session);
      },
      async createDraft(input) {
        await delay(200);
        const text = (input.text ?? '').trim();
        const session: Session = {
          id: nid('ses'),
          name: text ? text.split(/\s+/).slice(0, 6).join(' ') : 'New session',
          client: '',
          kind: 'general',
          scope: [],
          targets: [],
          exclusions: [],
          status: 'planning',
          createdAt: now(),
          servers: [],
          noiseProfile: 'balanced',
          interceptionMode: 'autonomous',
          findingsCount: 0,
          severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
        };
        const run: Run = {
          id: nid('run'),
          sessionId: session.id,
          name: 'Planning',
          kind: 'planning',
          status: 'planning',
          phase: 'Planning',
          startedAt: now(),
          elapsedSec: 0,
          tokens: 0,
          costUsd: 0,
          model: settings.llm.model,
        };
        session.activeRunId = run.id;
        db.sessions.unshift(session);
        db.runs.unshift(run);
        if (text) {
          const first: ChatMessage = { id: nid('msg'), runId: run.id, role: 'operator', text, ts: now(), ...(input.attachments?.length ? { attachments: input.attachments } : {}) };
          db.chat.push(first);
          planReply(run.id, first);
        }
        return sessionView(session);
      },
      async start(id) {
        await delay(200);
        const session = requireSession(id);
        if (session.status !== 'planning') {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'This session has already started.' });
        }
        const problem = startProblem(session);
        if (problem) throw unprocessable(problem);
        const started = beginRun(session);
        return { session: sessionView(started.session), run: structuredClone(started.run) };
      },
      async update(id, input) {
        await delay(100);
        const session = requireSession(id);
        if (input.status === 'active' && session.status === 'planning') {
          throw unprocessable('This session is still planning. Start the run to make it active.');
        }
        const { proxyId, vpnProfileId, serverId, servers, ...rest } = input;
        const nextProxy = proxyId === undefined ? session.proxyId : (proxyId || undefined);
        const nextVpn = vpnProfileId === undefined ? session.vpnProfileId : (vpnProfileId || undefined);
        checkEgress(input.kind ?? session.kind, nextProxy, nextVpn);
        checkProxy(proxyId);
        Object.assign(session, rest, { proxyId: nextProxy, vpnProfileId: nextVpn });
        if (serverId !== undefined) {
          session.serverId = serverId || undefined;
          session.servers = [
            ...session.servers.filter((x) => x.role !== 'execution'),
            ...(serverId ? [{ serverId, role: 'execution' as const }] : []),
          ];
        }
        if (servers !== undefined) {
          session.servers = [...session.servers.filter((x) => x.role === 'execution'), ...servers];
        }
        return sessionView(session);
      },
      async remove(id) {
        await delay(100);
        const i = db.sessions.findIndex((x) => x.id === id);
        if (i < 0) throw notFound('session not found');
        if (db.runs.some((r) => r.sessionId === id && LIVE_RUN_STATUSES.includes(r.status))) {
          throw Object.assign(new Error('409 Conflict'), {
            status: 409,
            detail: 'This session has a run in progress. Stop it before deleting the session.',
          });
        }
        db.sessions.splice(i, 1);
      },
      async setActiveRun(id, runId) {
        await delay(100);
        const session = requireSession(id);
        if (!db.runs.some((r) => r.id === runId && r.sessionId === id)) {
          throw new Error(`run ${runId} not found`);
        }
        session.activeRunId = runId;
        return sessionView(session);
      },
    },

    sessionServers: {
      async list(sessionId) {
        await delay();
        return structuredClone(requireSession(sessionId).servers);
      },
      async attach(sessionId, input) {
        await delay();
        const session = requireSession(sessionId);
        checkServer(input.serverId);
        const singular = input.role === 'execution' || input.role === 'mobile';
        session.servers = session.servers.filter((sv) =>
          singular ? sv.role !== input.role : !(sv.role === input.role && sv.serverId === input.serverId),
        );
        session.servers.push({ serverId: input.serverId, role: input.role });
        if (input.role === 'execution') session.serverId = input.serverId;
        return structuredClone(session.servers);
      },
      async detach(sessionId, serverId, role) {
        await delay();
        const session = requireSession(sessionId);
        session.servers = session.servers.filter((sv) => !(sv.serverId === serverId && sv.role === role));
        if (role === 'execution' && session.serverId === serverId) session.serverId = undefined;
        return structuredClone(session.servers);
      },
    },

    files: {
      async list(sessionId) {
        await delay();
        return structuredClone(db.files.filter((f) => f.sessionId === sessionId));
      },
      async forFinding(sessionId, findingId) {
        await delay();
        return structuredClone(
          db.files.filter((f) => f.sessionId === sessionId && f.findingId === findingId),
        );
      },
      async upload(sessionId, file, kind) {
        await delay(150);
        const meta = {
          id: nid('file'),
          sessionId,
          filename: file.name,
          kind: kind ?? 'upload',
          contentType: file.type || 'application/octet-stream',
          size: file.size,
          visibility: 'private',
          source: 'operator',
          createdAt: now(),
        };
        db.files.unshift(meta);
        return structuredClone(meta);
      },
      async remove(fileId) {
        await delay();
        const i = db.files.findIndex((f) => f.id === fileId);
        if (i >= 0) db.files.splice(i, 1);
      },
      async attach(sessionId, file, name, opts) {
        await delay(150);
        const type = file.type || 'application/octet-stream';
        const kind = opts?.voice ? 'audio' : kindOf(type);
        const meta = {
          id: nid('file'),
          sessionId,
          filename: name,
          kind: opts?.voice ? 'voice' : 'chat',
          contentType: type,
          size: file.size,
          visibility: 'private',
          source: 'operator',
          createdAt: now(),
        };
        db.files.unshift(meta);
        try {
          objectUrls.set(meta.id, URL.createObjectURL(file));
        } catch {
          objectUrls.delete(meta.id);
        }
        const att: ChatAttachment = {
          fileId: meta.id,
          filename: name,
          contentType: type,
          size: file.size,
          kind,
          inline: kind !== 'file',
          ...(opts?.voice ? { voice: true } : {}),
        };
        return att;
      },
      downloadUrl(fileId) {
        return DEMO_URLS[fileId] ?? objectUrls.get(fileId) ?? `/mock/files/${fileId}`;
      },
      viewUrl(fileId) {
        return DEMO_URLS[fileId] ?? objectUrls.get(fileId) ?? `/mock/files/${fileId}/view`;
      },
      thumbUrl(fileId) {
        return DEMO_URLS[fileId] ?? objectUrls.get(fileId) ?? `/mock/files/${fileId}/thumb`;
      },
    },

    intel: {
      async get() {
        await delay();
        return {
          entities: [
            { id: 'e-person', type: 'person', value: 'Jane Roe', label: 'CTO', source: 'linkedin', meta: {}, createdAt: now() },
            { id: 'e-email', type: 'email', value: 'jane.roe@acme-corp.io', label: '', source: 'hunter.io', meta: {}, createdAt: now() },
            { id: 'e-user', type: 'username', value: 'jroe', label: '', source: 'github', meta: {}, createdAt: now() },
            { id: 'e-breach', type: 'breach', value: 'Collection#1 (2019)', label: '', source: 'hibp', meta: {}, createdAt: now() },
            { id: 'e-org', type: 'org', value: 'ACME Corp', label: '', source: 'whois', meta: {}, createdAt: now() },
          ],
          relations: [
            { fromId: 'e-email', toId: 'e-person', label: 'owned by' },
            { fromId: 'e-user', toId: 'e-person', label: 'owned by' },
            { fromId: 'e-person', toId: 'e-org', label: 'member of' },
            { fromId: 'e-email', toId: 'e-breach', label: 'exposed in' },
          ],
        };
      },
    },

    runs: {
      async list(sessionId) {
        await delay();
        return structuredClone(db.runs.filter((r) => r.sessionId === sessionId).map(context.decorate));
      },
      async recent(limit = 8) {
        await delay();
        return recentRuns(db, limit);
      },
      async get(id) {
        await delay();
        const run = db.runs.find((r) => r.id === id);
        if (!run) throw new Error(`run ${id} not found`);
        return structuredClone(context.decorate(run));
      },
      async create(sessionId, input) {
        await delay(200);
        const session = requireSession(sessionId);
        if (session.status === 'planning') {
          throw Object.assign(new Error('409 Conflict'), {
            status: 409,
            detail: 'This session is still planning. Start the run from the chat or Session settings.',
          });
        }
        if (db.runs.some((r) => r.sessionId === sessionId && LIVE_RUN_STATUSES.includes(r.status))) {
          throw Object.assign(new Error('409 Conflict'), {
            status: 409,
            detail: 'this session already has a run in progress; stop it or wait for it to finish',
          });
        }
        const run: Run = {
          id: nid('run'),
          sessionId,
          name: input.name?.trim() ? input.name : defaultRunName(db.runs, session, input.instruction),
          status: 'running',
          phase: 'Reconnaissance',
          startedAt: now(),
          elapsedSec: 0,
          activeSince: now(),
          tokens: 0,
          costUsd: 0,
          model:
            input.model ||
            session.model ||
            db.runs.find((r) => r.sessionId === sessionId && r.model)?.model ||
            settings.llm.model,
        };
        db.runs.unshift(run);
        session.activeRunId = run.id;
        return structuredClone(run);
      },
      async pause(id) {
        return setRunStatus(db, id, 'paused', context.statusChanged);
      },
      async resume(id) {
        return setRunStatus(db, id, 'running', context.statusChanged);
      },
      async stop(id) {
        clearWaiting(id);
        return setRunStatus(db, id, 'stopped', context.statusChanged);
      },
      async retryPlanning(runId) {
        await delay();
        if (!planningSession(runId)) {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'This session has already started.' });
        }
        const last = [...db.chat].reverse().find((m) => m.runId === runId && m.role === 'operator');
        planReply(runId, last);
      },
      async plan(runId) {
        await delay();
        const run = db.runs.find((r) => r.id === runId);
        if (!run) throw new Error(`run ${runId} not found`);
        return structuredClone(run.plan ?? []);
      },
      ...context.client,
    },

    agents: {
      async graph(runId) {
        await delay();
        return context.graph(runId);
      },
      async get(id) {
        await delay();
        const runs = db.runs.flatMap((r) => context.graph(r.id).nodes);
        const agent = runs.find((a) => a.id === id);
        if (!agent) throw new Error(`agent ${id} not found`);
        return agent;
      },
      subscribe: context.subscribe,
    },

    findings: {
      async list(sessionId, params) {
        await delay();
        const mine = db.findings.filter((f) => f.sessionId === sessionId);
        return structuredClone(
          params?.agentId ? mine.filter((f) => f.decisionId?.startsWith(`dec-${params.agentId}-`)) : mine,
        );
      },
      async get(id) {
        await delay();
        const finding = db.findings.find((f) => f.id === id);
        if (!finding) throw notFound(`finding ${id} not found`);
        return structuredClone(finding);
      },
      async create(sessionId, input) {
        await delay(200);
        requireSession(sessionId);
        const title = validateFindingTitle(input.title);
        const severity = validateFindingSeverity(input.severity);
        const status = input.status ?? 'candidate';
        if (!FINDING_STATUSES.includes(status)) throw unprocessable(`invalid status: ${status}`);
        const cvssVector = normalizeFindingVector(input.cvssVector);
        const validatedCvss =
          input.cvss !== undefined && input.cvss !== null ? validateFindingCvss(input.cvss) : null;
        const cvss = cvssVector !== null
          ? (cvssBaseScore(cvssVector) ?? 0.0)
          : (validatedCvss ?? DEFAULT_CVSS[severity]);
        const location = input.location === undefined ? '' : input.location;
        if (typeof location !== 'string') throw unprocessable('location must be a string');
        const description =
          input.description === undefined ? null : validateFindingOptionalText('description', input.description);
        const remediation =
          input.remediation === undefined ? null : validateFindingOptionalText('remediation', input.remediation);
        const finding: Finding = {
          id: nid('RC'),
          sessionId,
          runId: null,
          title,
          severity,
          cvss,
          cvssVector,
          cwe: normalizeFindingCwe(input.cwe),
          references: normalizeFindingReferences(input.references),
          location: location.trim(),
          status,
          description,
          remediation,
          createdBy: currentActor,
          updatedAt: null,
          createdAt: new Date().toISOString(),
        };
        db.findings.push(finding);
        const changes: Record<string, FindingFieldChange> = {};
        for (const field of CREATED_FINDING_FIELDS) {
          const val = finding[field];
          if (val !== null && val !== undefined && !(Array.isArray(val) && val.length === 0)) {
            changes[field] = { from: null, to: val };
          }
        }
        recordFindingHistory(finding, 'created', currentActor, changes);
        return structuredClone(finding);
      },
      async update(id, input) {
        await delay(200);
        const keys = Object.keys(input).filter(
          (k) => (input as Record<string, unknown>)[k] !== undefined,
        );
        const unexpected = keys.filter((k) => !EDITABLE_FINDING_FIELD_SET.has(k));
        if (unexpected.length > 0) {
          throw unprocessable(`fields cannot be edited: ${unexpected.sort().join(', ')}`);
        }
        const finding = db.findings.find((f) => f.id === id);
        if (!finding) throw notFound(`finding ${id} not found`);

        const processed: Partial<Finding> = {};
        const raw = input as Record<string, unknown>;
        if (keys.includes('title')) processed.title = validateFindingTitle(raw['title']);
        if (keys.includes('severity')) processed.severity = validateFindingSeverity(raw['severity']);
        if (keys.includes('cvss')) processed.cvss = validateFindingCvss(raw['cvss']);
        if (keys.includes('cvssVector')) {
          const vec = normalizeFindingVector(raw['cvssVector']);
          processed.cvssVector = vec;
          if (vec !== null) {
            const computed = cvssBaseScore(vec);
            if (computed !== null) processed.cvss = computed;
          }
        } else if (processed.cvss !== undefined && finding.cvssVector) {
          const scored = cvssBaseScore(finding.cvssVector);
          if (scored !== null && processed.cvss !== scored) {
            throw unprocessable('the score comes from the CVSS vector, so change or clear the vector to set another score');
          }
        }
        if (keys.includes('cwe')) processed.cwe = normalizeFindingCwe(raw['cwe']);
        if (keys.includes('references')) processed.references = normalizeFindingReferences(raw['references']);
        if (keys.includes('location')) {
          if (typeof raw['location'] !== 'string') throw unprocessable('location must be a string');
          processed.location = raw['location'].trim();
        }
        if (keys.includes('description')) {
          processed.description = validateFindingOptionalText('description', raw['description']);
        }
        if (keys.includes('remediation')) {
          processed.remediation = validateFindingOptionalText('remediation', raw['remediation']);
        }

        const changes: Record<string, FindingFieldChange> = {};
        for (const [k, next] of Object.entries(processed)) {
          const prev = (finding as unknown as Record<string, unknown>)[k] ?? null;
          if (!valuesEqual(prev, next)) {
            changes[k] = { from: prev, to: next };
          }
        }
        if (Object.keys(changes).length === 0) {
          return structuredClone(finding);
        }
        Object.assign(finding, processed, { updatedAt: new Date().toISOString() });
        recordFindingHistory(finding, 'edited', currentActor, changes);
        return structuredClone(finding);
      },
      async history(id) {
        await delay();
        const finding = db.findings.find((f) => f.id === id);
        if (!finding) throw notFound(`finding ${id} not found`);
        const entries = findingHistory
          .map((entry, idx) => ({ entry, idx }))
          .filter(({ entry }) => entry.findingId === id)
          .sort((a, b) => a.entry.createdAt.localeCompare(b.entry.createdAt) || a.idx - b.idx)
          .map(({ entry }) => entry);
        return structuredClone(entries);
      },
      async verify(id) {
        await delay(300);
        const finding = db.findings.find((f) => f.id === id);
        if (!finding) throw notFound(`finding ${id} not found`);
        if (finding.status !== 'verified') {
          const old = finding.status;
          finding.status = 'verified';
          finding.updatedAt = new Date().toISOString();
          recordFindingHistory(finding, 'status_changed', currentActor, {
            status: { from: old, to: 'verified' },
          });
        }
        return structuredClone(finding);
      },
      async setStatus(id, status) {
        await delay(200);
        if (!FINDING_STATUSES.includes(status)) throw unprocessable(`invalid status: ${status}`);
        const finding = db.findings.find((f) => f.id === id);
        if (!finding) throw notFound(`finding ${id} not found`);
        if (finding.status !== status) {
          const old = finding.status;
          finding.status = status;
          finding.updatedAt = new Date().toISOString();
          recordFindingHistory(finding, 'status_changed', currentActor, {
            status: { from: old, to: status },
          });
        }
        return structuredClone(finding);
      },
      async merge(primaryId, duplicateIds) {
        await delay(200);
        const primary = db.findings.find((f) => f.id === primaryId);
        if (!primary) throw notFound(`finding ${primaryId} not found`);
        for (const dupId of duplicateIds) {
          if (dupId === primaryId) continue;
          const dup = db.findings.find((f) => f.id === dupId);
          if (dup && dup.sessionId === primary.sessionId && dup.status !== 'dismissed') {
            const old = dup.status;
            dup.status = 'dismissed';
            dup.updatedAt = new Date().toISOString();
            recordFindingHistory(dup, 'status_changed', currentActor, {
              status: { from: old, to: 'dismissed' },
            });
          }
        }
        return structuredClone(primary);
      },
      async retest(_sessionId, findingId) {
        await delay(500);
        const finding = db.findings.find((f) => f.id === findingId);
        if (!finding) throw notFound(`finding ${findingId} not found`);
        finding.retestStatus = 'reproducible';
        finding.retestAt = new Date().toISOString();
        finding.retestEvidence = 'Simulated retest: vulnerability still present.';
        return structuredClone(finding);
      },
      async retestAll(sessionId) {
        await delay(500);
        let queued = 0;
        for (const f of db.findings) {
          if (f.sessionId === sessionId && f.status !== 'dismissed') queued++;
        }
        return { queued };
      },
    },

    shells: {
      async list(sessionId) {
        await delay();
        return structuredClone(db.shells.filter((s) => s.sessionId === sessionId));
      },
      async open(sessionId, input) {
        await delay();
        const shell = {
          id: nid('sh'),
          sessionId,
          kind: input.kind,
          label: input.label ?? input.kind,
          status: 'running' as const,
          pty: input.kind !== 'tool',
          buffer: '',
        };
        db.shells.push(shell);
        return structuredClone(shell);
      },
      async write(id, data) {
        await delay(40);
        const shell = db.shells.find((s) => s.id === id);
        if (shell) shell.buffer += data;
      },
      async close(id) {
        await delay();
        const shell = db.shells.find((s) => s.id === id);
        if (shell) shell.status = 'closed';
      },
    },

    listeners: {
      async list(sessionId) {
        await delay();
        return structuredClone(db.listeners.filter((l) => l.sessionId === sessionId));
      },
    },

    proxy: {
      async history(sessionId) {
        await delay();
        return structuredClone(
          db.proxy
            .filter((p) => p.sessionId === sessionId)
            .map(({ sessionId: _sessionId, ...entry }) => entry),
        );
      },
      async evidence(_sessionId, findingId) {
        await delay();
        return evidenceOf(findingId);
      },
      async bindEvidence(_sessionId, findingId, entryIds) {
        await delay();
        evidenceOf(findingId);
        for (const entry of db.proxy) {
          if (entryIds.includes(entry.id)) entry.findingId = findingId;
        }
        return evidenceOf(findingId);
      },
    },

    attackSurface: {
      async hosts(sessionId) {
        await delay();
        return structuredClone(db.hosts.filter((h: Host) => h.sessionId === sessionId));
      },
    },

    loot: {
      async list(sessionId) {
        await delay();
        return structuredClone(db.loot.filter((l: LootItem) => l.sessionId === sessionId));
      },
    },

    coverage: {
      async stats(sessionId) {
        await delay();
        const rows = coverageRows(sessionId);
        const tested = rows.filter((row) => row.tested).length;
        return {
          totalHosts: rows.length,
          testedHosts: tested,
          coveragePct: rows.length ? Math.round((tested / rows.length) * 1000) / 10 : 0,
          totalHits: rows.reduce((sum, row) => sum + row.hits, 0),
        };
      },
      async hosts(sessionId) {
        await delay();
        return coverageRows(sessionId);
      },
    },

    reports: {
      async list(sessionId) {
        await delay();
        return structuredClone((db.reports ?? []).filter((r) => r.sessionId === sessionId));
      },
      async get(id) {
        await delay();
        const r = (db.reports ?? []).find((x) => x.id === id);
        if (!r) throw new Error('404 report not found');
        return structuredClone(r);
      },
      async create(sessionId, input) {
        await delay(200);
        const report = {
          id: nid('rep'),
          sessionId,
          title: input.title,
          status: 'ready' as const,
          format: 'pdf',
          formats: input.formats ?? (['pdf', 'json', 'sarif'] as const),
          artifacts: { pdf: nid('f'), json: nid('f'), sarif: nid('f') },
          summary: 'Mock report generated.',
          createdAt: now(),
        };
        (db.reports ??= []).push(report as never);
        return structuredClone(report) as never;
      },
      async remove(id) {
        await delay();
        db.reports = (db.reports ?? []).filter((r) => r.id !== id);
      },
    },

    settings: {
      async get() {
        await delay();
        return structuredClone(settings);
      },
      async save(next) {
        await delay(200);
        settings = structuredClone(next);
        return structuredClone(settings);
      },
      async providers() {
        await delay();
        return structuredClone(PROVIDERS);
      },
      async providerKeys() {
        await delay();
        return mockKeys.map((providerId) => ({ providerId, hasKey: true, unreadable: false, apiBase: null }));
      },
      async setProviderKey(input) {
        await delay(150);
        if (!mockKeys.includes(input.providerId)) mockKeys.push(input.providerId);
        return { providerId: input.providerId, hasKey: true, unreadable: false, apiBase: input.apiBase ?? null };
      },
      async removeProviderKey(providerId) {
        await delay(150);
        mockKeys = mockKeys.filter((p) => p !== providerId);
      },
      async availableModels() {
        await delay();
        return PROVIDERS.filter((p) => !p.needsKey || mockKeys.includes(p.id)).flatMap((p) =>
          p.models.map((model) => describeModel(p.id, p.label, model)),
        );
      },
      async modelCatalog() {
        await delay();
        const chat = PROVIDERS.flatMap((p) => p.models.map((model) => describeModel(p.id, p.label, model)));
        const extra = Object.values(HELPER_MODELS)
          .flat()
          .filter((m) => !chat.some((c) => c.provider === m.provider && c.model === m.model))
          .map((m) => describeModel(m.provider, providerLabel(m.provider), m.model));
        return [...chat, ...extra.filter((m, i) => extra.findIndex((x) => x.model === m.model) === i)];
      },
      async helpers(main) {
        await delay();
        return structuredClone(helperStatus(main));
      },
      async embeddings() {
        await delay();
        return structuredClone(embeddingStatus());
      },
      async ngrokStatus() {
        await delay();
        return { configured: mockNgrok };
      },
      async setNgrokToken() {
        await delay(150);
        mockNgrok = true;
        return { configured: true };
      },
      async clearNgrokToken() {
        await delay(150);
        mockNgrok = false;
      },
      async setupStatus() {
        await delay();
        return { hasAiKey: mockKeys.length > 0, hasNgrok: mockNgrok, dismissed: [...mockDismissed] };
      },
      async dismissSetupAction(action) {
        await delay(150);
        if (!mockDismissed.includes(action)) mockDismissed.push(action);
        return { hasAiKey: mockKeys.length > 0, hasNgrok: mockNgrok, dismissed: [...mockDismissed] };
      },
    },

    servers: {
      async list() {
        await delay();
        return structuredClone(db.servers);
      },
      async get(id) {
        await delay();
        const server = db.servers.find((s) => s.id === id);
        if (!server) throw new Error('404 server not found');
        return structuredClone(server);
      },
      async create(input) {
        await delay(200);
        const server: Server = {
          id: nid('srv'),
          name: input.name,
          host: input.host,
          username: input.username,
          region: input.region,
          status: 'unchecked',
          runningSessions: 0,
          createdAt: now(),
        };
        db.servers.push(server);
        return structuredClone(server);
      },
      async update(id, input) {
        await delay();
        const server = db.servers.find((s) => s.id === id);
        if (!server) throw new Error('404 server not found');
        Object.assign(server, {
          ...(input.name !== undefined && { name: input.name }),
          ...(input.host !== undefined && { host: input.host }),
          ...(input.username !== undefined && { username: input.username }),
          ...(input.region !== undefined && { region: input.region }),
          status: 'unchecked' as const,
        });
        return structuredClone(server);
      },
      async test(id) {
        await delay(700);
        const server = db.servers.find((s) => s.id === id);
        if (!server) throw new Error('404 server not found');
        const ok = /localhost|127\.0\.0\.1|10\.|192\.168\./.test(server.host);
        Object.assign(server, {
          status: ok ? ('connected' as const) : ('error' as const),
          latencyMs: ok ? 42 : undefined,
          os: ok ? 'Linux 6.1.0' : undefined,
          cpu: ok ? 4 : undefined,
          ramGb: ok ? 8 : undefined,
          lastCheck: now(),
          lastError: ok ? undefined : 'connection refused',
        });
        return {
          ok,
          status: server.status,
          latencyMs: server.latencyMs,
          hostname: ok ? server.name : undefined,
          os: server.os,
          cpu: server.cpu,
          ramGb: server.ramGb,
          ip: ok ? server.host : undefined,
          output: ok ? 'H:host\nU:Linux 6.1.0\nC:4\nM:8192' : '',
          error: ok ? undefined : 'connection refused',
        };
      },
      async remove(id) {
        await delay();
        refuseWhileUsed(
          db.sessions.filter((s) => s.serverId === id || s.servers.some((x) => x.serverId === id)).length,
          'server',
        );
        const i = db.servers.findIndex((s) => s.id === id);
        if (i >= 0) db.servers.splice(i, 1);
      },
    },

    proxies: {
      async list() {
        await delay();
        return structuredClone(db.proxies);
      },
      async get(id) {
        await delay();
        const proxy = db.proxies.find((p) => p.id === id);
        if (!proxy) throw new Error('404 proxy not found');
        return structuredClone(proxy);
      },
      async create(input) {
        await delay(160);
        const proxy: Proxy = {
          id: nid('px'),
          label: input.label,
          url: input.url,
          kind: input.kind,
          auth: input.auth,
          username: input.username,
          status: 'unchecked',
        };
        db.proxies.push(proxy);
        return structuredClone(proxy);
      },
      async update(id, input) {
        await delay();
        const proxy = db.proxies.find((p) => p.id === id);
        if (!proxy) throw new Error('404 proxy not found');
        Object.assign(proxy, {
          ...(input.label !== undefined && { label: input.label }),
          ...(input.url !== undefined && { url: input.url }),
          ...(input.kind !== undefined && { kind: input.kind }),
          ...(input.auth !== undefined && { auth: input.auth }),
          ...(input.username !== undefined && { username: input.username }),
          status: 'unchecked' as const,
        });
        return structuredClone(proxy);
      },
      async test(id) {
        await delay(600);
        const proxy = db.proxies.find((p) => p.id === id);
        if (!proxy) throw new Error('404 proxy not found');
        const ok = !/dead|10\.8\./.test(`${proxy.status} ${proxy.url}`);
        Object.assign(proxy, {
          status: ok ? ('healthy' as const) : ('dead' as const),
          latencyMs: ok ? 96 : undefined,
          egressIp: ok ? '203.0.113.7' : undefined,
          lastCheck: now(),
          lastError: ok ? undefined : 'connection refused',
        });
        return {
          ok,
          status: proxy.status,
          latencyMs: proxy.latencyMs,
          egressIp: proxy.egressIp,
          output: ok ? 'egress IP via proxy: 203.0.113.7' : '',
          error: ok ? undefined : 'connection refused',
        };
      },
      async remove(id) {
        await delay();
        refuseWhileUsed(db.sessions.filter((s) => s.proxyId === id).length, 'proxy');
        const i = db.proxies.findIndex((p) => p.id === id);
        if (i >= 0) db.proxies.splice(i, 1);
      },
    },

    vpn: {
      async list() {
        await delay();
        return db.vpnProfiles.map(vpnView);
      },
      async get(id) {
        await delay();
        return vpnView(requireVpn(id));
      },
      async create(input) {
        await delay(160);
        const kind: VpnKind = input.kind ?? (/^\s*\[interface\]/im.test(input.config) ? 'wireguard' : 'openvpn');
        const remote =
          kind === 'wireguard'
            ? /endpoint\s*=\s*([^\s:]+):(\d+)/i.exec(input.config)
            : /^\s*remote\s+(\S+)(?:\s+(\d+))?/im.exec(input.config);
        if (!remote) {
          throw Object.assign(new Error('422 Unprocessable Entity'), {
            status: 422,
            detail:
              kind === 'wireguard'
                ? 'A [Peer] section has no Endpoint, so there is no server to connect to.'
                : "This is not an OpenVPN client config: it has no 'remote' server line.",
          });
        }
        const needsCredentials = kind === 'openvpn' && /^\s*auth-user-pass/im.test(input.config);
        if (needsCredentials && !(input.username && input.password)) {
          throw Object.assign(new Error('422 Unprocessable Entity'), {
            status: 422,
            detail: 'This config asks for a username and password. Add them with the profile.',
          });
        }
        const profile: VpnProfile = {
          id: nid('vpn'),
          name: input.name,
          kind,
          username: kind === 'openvpn' ? input.username : undefined,
          hasPassword: kind === 'openvpn' && !!input.password,
          summary: {
            remoteHost: remote[1],
            remotePort: remote[2] ? Number(remote[2]) : kind === 'openvpn' ? 1194 : undefined,
            protocol: kind === 'wireguard' || !/proto\s+tcp/i.test(input.config) ? 'udp' : 'tcp',
            inline: ['ca', 'cert', 'key', 'tls-auth'].filter((t) => input.config.includes(`<${t}>`)),
            hasInlineCerts: input.config.includes('<ca>'),
            needsCredentials,
            redirectGateway: /redirect-gateway/i.test(input.config),
            fullTunnel: /0\.0\.0\.0\/0/.test(input.config),
            routes: [],
            addresses: [],
            allowedIps: [],
            dns: [],
            hasPresharedKey: /presharedkey/i.test(input.config),
            keepalive: /persistentkeepalive/i.test(input.config),
            warnings: [],
          },
          status: 'unchecked',
          routes: [],
          sessions: 0,
          connectedSessions: [],
          createdAt: now(),
        };
        db.vpnProfiles.unshift(profile);
        return vpnView(profile);
      },
      async update(id, input) {
        await delay();
        const profile = requireVpn(id);
        if (input.name !== undefined) profile.name = input.name;
        if (input.username !== undefined && profile.kind === 'openvpn') profile.username = input.username;
        if (input.password) profile.hasPassword = true;
        if (input.config !== undefined || input.username !== undefined || input.password) {
          Object.assign(profile, { status: 'unchecked' as const, tunnelIp: undefined, lastError: undefined, routes: [] });
        }
        return vpnView(profile);
      },
      async test(id) {
        await delay(900);
        const profile = requireVpn(id);
        const ok = !/unreachable|192\.0\.2\./.test(`${profile.name} ${profile.summary.remoteHost ?? ''}`);
        const tunnelIp = profile.kind === 'wireguard' ? '10.66.0.2' : '10.10.14.7';
        const routes = profile.kind === 'wireguard' ? ['10.66.0.0/24'] : ['10.10.10.0/23', '10.129.0.0/16'];
        const iface = profile.kind === 'wireguard' ? 'rcwg0' : 'rcvpn0';
        const label = profile.kind === 'wireguard' ? 'WireGuard' : 'OpenVPN';
        Object.assign(profile, {
          status: ok ? ('connected' as const) : ('failed' as const),
          lastCheck: now(),
          tunnelIp: ok ? tunnelIp : undefined,
          routes: ok ? routes : [],
          lastError: ok ? undefined : 'The tunnel did not come up within 45 seconds. Last client log line: UDPv4 link remote',
        });
        return ok
          ? {
              ok,
              status: 'connected' as const,
              interface: iface,
              tunnelIp,
              routes,
              output: `${label} connected on ${iface}\ntunnel address ${tunnelIp}\nroutes ${routes.join(', ')}`,
            }
          : { ok, status: 'failed' as const, routes: [], output: '', error: profile.lastError };
      },
      async remove(id) {
        await delay();
        refuseWhileUsed(db.sessions.filter((s) => s.vpnProfileId === id).length, 'VPN profile', 'VPN');
        const i = db.vpnProfiles.findIndex((p) => p.id === id);
        if (i >= 0) db.vpnProfiles.splice(i, 1);
      },
      async reconnect(sessionId) {
        await delay();
        const session = requireSession(sessionId);
        if (!session.vpnProfileId) {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'This session does not use a VPN.' });
        }
        const profile = requireVpn(session.vpnProfileId);
        session.vpnState = {
          ...session.vpnState,
          status: 'connected',
          profileId: profile.id,
          tunnelIp: profile.tunnelIp,
          routes: [...profile.routes],
          updatedAt: now(),
        };
        return sessionView(session);
      },
      async disconnect(sessionId) {
        await delay();
        const session = requireSession(sessionId);
        if (!session.vpnProfileId) {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'This session does not use a VPN.' });
        }
        session.vpnState = {
          ...(session.vpnState ?? { routes: [] }),
          status: 'disconnected',
          kept: false,
          profileId: session.vpnProfileId,
          updatedAt: now(),
        };
        return sessionView(session);
      },
    },

    chat: {
      async history(runId) {
        await delay();
        return structuredClone(db.chat.filter((m) => m.runId === runId));
      },
      async sessionHistory(sessionId) {
        await delay();
        const runIds = new Set(db.runs.filter((r) => r.sessionId === sessionId).map((r) => r.id));
        return structuredClone(db.chat.filter((m) => runIds.has(m.runId)));
      },
      async send(runId, text, opts) {
        await delay(120);
        const msg: ChatMessage = {
          id: nid('msg'), runId, role: 'operator', text, ts: now(),
          ...(opts?.attachments?.length ? { attachments: opts.attachments } : {}),
          ...(opts?.priority ? { priority: true } : {}),
          ...(opts?.playbooks?.length ? { playbooks: opts.playbooks } : {}),
        };
        const planning = planningSession(runId);
        if (planning && opts?.playbooks?.length) {
          throw unprocessable('Playbooks apply once the run starts. Start the run, then attach them.');
        }
        const pending = pendingStart.delete(runId);
        const lastSaid = [...db.chat].reverse().find((m) => m.runId === runId && m.role === 'assistant');
        const starting = !!planning && pending && lastSaid?.card?.type === 'start' && CONFIRM.test(text);
        const live = isLive(runId);
        const asked = !!db.runs.find((r) => r.id === runId)?.waitingForOperator;
        const direct = starting || asked || (live && !!opts?.priority);
        const busy = waitingMessages.some((m) => m.runId === runId) || !!replyInProgress(runId);
        if (busy && !direct) {
          const waiting: ChatMessage = { ...msg, queued: true };
          waitingMessages.push(waiting);
          return structuredClone(waiting);
        }
        db.chat.push(msg);
        clearWaiting(runId);
        if (planning) {
          if (starting) {
            const problem = startProblem(planning);
            if (problem) postAssistant(runId, `The run cannot start yet. ${problem}`);
            else beginRun(planning);
          } else {
            planReply(runId, msg);
          }
          return structuredClone(msg);
        }
        runReply(msg);
        return structuredClone(msg);
      },
      async queue(runId) {
        await delay();
        return structuredClone(waitingMessages.filter((m) => m.runId === runId));
      },
      async unqueue(runId, messageId) {
        await delay();
        const at = waitingMessages.findIndex((m) => m.runId === runId && m.id === messageId);
        if (at < 0) {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'This message is no longer in the queue.' });
        }
        waitingMessages.splice(at, 1);
      },
      async sendQueued(runId, messageId) {
        await delay();
        const at = waitingMessages.findIndex((m) => m.runId === runId && m.id === messageId);
        if (at < 0) {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'This message is no longer in the queue.' });
        }
        waitingMessages.unshift(...waitingMessages.splice(at, 1));
        if (!stopAnswer(runId, deliverQueued)) deliverQueued(runId);
      },
      async replyInProgress(runId) {
        await delay();
        const last = [...db.chat].reverse().find((m) => m.runId === runId && m.role === 'operator');
        return { messageId: (answering.has(runId) && !isLive(runId) && last?.id) || null };
      },
      async stopReply(runId, messageId) {
        await delay();
        if (db.runs.find((r) => r.id === runId)?.status === 'running') {
          postAssistant(runId, 'Any running commands were cancelled. The run continues.', { type: 'stopped' });
          return;
        }
        const last = [...db.chat].reverse().find((m) => m.runId === runId && m.role === 'operator');
        if ((messageId && messageId !== last?.id) || !stopAnswer(runId)) {
          throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'There is no reply in progress to stop.' });
        }
      },
      async transcribe(runId) {
        await delay(400);
        const hear = helperStatus({ runId }).find((h) => h.task === 'hear_audio');
        if (!hear?.available || !hear.effective) {
          throw Object.assign(new Error('409 transcribe'), { status: 409, detail: hear?.reason ?? 'No transcription model.' });
        }
        return {
          text: 'Check the admin login for default credentials before anything else.',
          model: `${hear.effective.provider}/${hear.effective.model}`,
          costUsd: 0.0004,
        };
      },
      async speech(messageId) {
        await delay(300);
        const msg = db.chat.find((m) => m.id === messageId);
        const speak = helperStatus(msg ? { runId: msg.runId } : undefined).find((h) => h.task === 'speak');
        if (!speak?.available) {
          throw Object.assign(new Error('409 speech'), { status: 409, detail: speak?.reason ?? 'No speech model.' });
        }
        return dataUrlBlob(DEMO_VOICE);
      },
      subscribe(runId, cb): Unsubscribe {
        const set = chatSubs.get(runId) ?? new Set<(m: ChatMessage) => void>();
        set.add(cb);
        chatSubs.set(runId, set);
        if (!chatProducers.has(runId)) {
          const emitQuestion = () => {
            if (db.runs.find((r) => r.id === runId)?.kind === 'planning') return;
            const q = mkQuestion(runId);
            db.chat.push(q);
            markWaiting(q);
            chatSubs.get(runId)?.forEach((fn) => fn(structuredClone(q)));
          };
          const first = setTimeout(emitQuestion, 6000);
          const timer = setInterval(emitQuestion, 30000);
          chatProducers.set(runId, () => {
            clearTimeout(first);
            clearInterval(timer);
          });
        }
        return () => {
          set.delete(cb);
          if (set.size > 0) return;
          chatProducers.get(runId)?.();
          chatProducers.delete(runId);
        };
      },
    },

    events: {
      async history(runId, params) {
        await delay();
        if (params?.source || params?.type || params?.agentId) {
          return context
            .events(runId)
            .filter((e) => (!params.source || e.source === params.source) && (!params.type || e.type === params.type))
            .filter((e) => !params.agentId || e.agentId === params.agentId)
            .slice(0, params.limit);
        }
        const offset = params?.offset ?? 0;
        return structuredClone(eventLog(runId).slice(offset, offset + (params?.limit ?? 1000)));
      },
      async sessionHistory(sessionId, params) {
        await delay();
        const mine = db.runs.filter((r) => r.sessionId === sessionId);
        const events = [
          ...knowledgeEvents(knowledge, mine),
          ...mine.flatMap((r) => context.events(r.id).filter((e) => e.type === 'compaction')),
        ];
        return events.filter((e) => !params?.type || e.type === params.type);
      },
      subscribe(runId, cb): Unsubscribe {
        const subs = eventSubs.get(runId) ?? new Set();
        eventSubs.set(runId, subs);
        subs.add(cb);
        if (!eventTimers.has(runId)) {
          eventTimers.set(
            runId,
            setInterval(() => {
              const tpl = eventTemplates[Math.floor(Math.random() * eventTemplates.length)]!;
              const e: EventMsg = { ...tpl, id: nid('ev'), ts: now(), runId };
              logEvent(e);
              subs.forEach((fn) => fn(structuredClone(e)));
            }, 2200),
          );
        }
        const off = context.onEvent(runId, (e) => {
          logEvent(e);
          cb(e);
        });
        return () => {
          off();
          subs.delete(cb);
          if (subs.size > 0) return;
          clearInterval(eventTimers.get(runId));
          eventTimers.delete(runId);
        };
      },
    },

    shellIO: {
      subscribe(shellId, cb): Unsubscribe {
        const shell = db.shells.find((s) => s.id === shellId);
        const lines = shellLines(shell?.kind ?? 'tool');
        let i = 0;
        const timer = setInterval(() => {
          const line = lines[i % lines.length]!;
          cb(line + '\n');
          i += 1;
        }, 1600);
        return () => clearInterval(timer);
      },
    },
    browser: {
      async start(sessionId) {
        return { ok: true, owner: browserOwners.get(sessionId) ?? 'agent' };
      },
      async control(sessionId, owner, { claim, ifHeld } = {}) {
        const current = browserState(sessionId);
        const claimKey = `${sessionId}:${claim}`;
        if (owner === 'operator') {
          if (claim && releasedBrowserClaims.has(claimKey)) return current;
          const claimLogin = claim ? (browserClaimLogins.get(claimKey) ?? browserLoginId) : browserLoginId;
          if (endedBrowserLogins.has(claimLogin)) return current;
          if (claim) {
            browserClaimLogins.set(claimKey, claimLogin);
            browserHolders.set(sessionId, claim);
          } else {
            browserHolders.delete(sessionId);
          }
          browserHolderLogins.set(sessionId, claimLogin);
        } else {
          if (claim) releasedBrowserClaims.add(claimKey);
          if (ifHeld && (!claim || browserHolders.get(sessionId) !== claim)) return current;
          browserHolders.delete(sessionId);
          browserHolderLogins.delete(sessionId);
        }
        browserOwners.set(sessionId, owner);
        nextBrowserRev(sessionId);
        emitBrowserOwner(sessionId);
        return browserState(sessionId);
      },
      subscribe(sessionId, cb) {
        const subs = browserSubs.get(sessionId) ?? new Set();
        subs.add(cb);
        browserSubs.set(sessionId, subs);
        const timer = setTimeout(() => {
          if (subs.has(cb)) cb(browserState(sessionId));
        }, 0);
        return () => {
          clearTimeout(timer);
          subs.delete(cb);
          if (subs.size === 0) browserSubs.delete(sessionId);
        };
      },
      vncUrl(sessionId) {
        return `ws://mock/api/v1/ws/browser/${sessionId}`;
      },
    },
    device: {
      screenUrl(sessionId) {
        return `ws://mock/api/v1/ws/device/${sessionId}`;
      },
    },
    system: createMockSystem(),
    reconnectLive() {},
    notifications: (() => {
      const iso = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
      let items: Notification[] = [
        {
          id: 'ntf-1',
          kind: 'run_failed',
          title: 'Run failed',
          body: 'Globex Internal Netpen run stopped with an error.',
          link: 'sessions/ses-globex',
          read: false,
          createdAt: iso(8),
        },
        {
          id: 'ntf-2',
          kind: 'finding',
          title: 'Critical finding',
          body: 'SQL injection (error-based to union) on /api/v2/search.',
          link: 'findings?session=ses-acme',
          read: false,
          createdAt: iso(41),
        },
        {
          id: 'ntf-3',
          kind: 'run_completed',
          title: 'Run completed',
          body: 'ACME External Q3 run finished.',
          link: 'sessions/ses-acme',
          read: false,
          createdAt: iso(184),
        },
        {
          id: 'ntf-4',
          kind: 'report_ready',
          title: 'Report ready',
          body: 'Assessment of ACME External Q3 is ready to download.',
          link: 'reports?session=ses-acme',
          read: true,
          createdAt: iso(1440),
        },
      ];
      const feed = () => ({
        items: structuredClone(items),
        unread: items.filter((n) => !n.read).length,
      });
      return {
        async list(params) {
          await delay();
          const kinds = (params?.kind ?? '').split(',').filter(Boolean);
          const all = feed();
          return {
            ...all,
            items: all.items
              .filter((n) => (!params?.unread || !n.read) && (!kinds.length || kinds.includes(n.kind)))
              .slice(0, params?.limit ?? 50),
          };
        },
        async markRead(id: string) {
          await delay(80);
          items = items.map((n) => (n.id === id ? { ...n, read: true } : n));
          return feed();
        },
        async markAllRead() {
          await delay(120);
          items = items.map((n) => ({ ...n, read: true }));
          return feed();
        },
        subscribe() {
          return () => {};
        },
      };
    })(),
    interceptions: (() => {
      const rules: InterceptionRule[] = [];
      const events: InterceptionEvent[] = [];
      return {
        async listRules(sessionId: string) {
          await delay(80);
          return structuredClone(rules.filter((r) => r.sessionId === sessionId));
        },
        async createRule(_sessionId: string, input: { pattern: string; patternType?: string; toolFilter?: string; action?: string }) {
          await delay(100);
          const rule: InterceptionRule = {
            id: `ir-${Math.random().toString(36).slice(2, 10)}`,
            sessionId: _sessionId,
            pattern: input.pattern,
            patternType: (input.patternType ?? 'literal') as InterceptionRule['patternType'],
            toolFilter: input.toolFilter,
            action: (input.action ?? 'pause') as InterceptionRule['action'],
            createdAt: new Date().toISOString(),
          };
          rules.push(rule);
          return structuredClone(rule);
        },
        async deleteRule(_sessionId: string, ruleId: string) {
          await delay(80);
          const idx = rules.findIndex((r) => r.id === ruleId);
          if (idx >= 0) rules.splice(idx, 1);
        },
        async listEvents(_sessionId: string, params?: Record<string, unknown>) {
          await delay(80);
          let filtered = events;
          if (params?.status) filtered = filtered.filter((e) => e.status === params.status);
          return structuredClone(filtered);
        },
        async decideEvent(
          _sessionId: string,
          eventId: string,
          input: { status: string; approveToolForRun?: boolean },
        ) {
          await delay(100);
          const ev = events.find((e) => e.id === eventId);
          if (!ev) throw new Error('event not found');
          if (ev.status !== 'pending') {
            throw Object.assign(new Error('409 Conflict'), {
              status: 409,
              detail: `This call was already ${ev.status}.`,
            });
          }
          const decidedAt = new Date().toISOString();
          ev.status = input.status as InterceptionEvent['status'];
          ev.decidedBy = 'human';
          ev.decidedAt = decidedAt;
          if (input.status === 'approved' && input.approveToolForRun) {
            for (const other of events) {
              if (other.id !== ev.id && other.runId === ev.runId && other.toolName === ev.toolName && other.status === 'pending') {
                other.status = 'approved';
                other.decidedBy = ev.decidedBy;
                other.decidedAt = decidedAt;
              }
            }
          }
          return structuredClone(ev);
        },
      };
    })(),
    memory: {
      engagements: async () => { await delay(); return []; },
      engagementCount: async () => { await delay(); return { total: 0 }; },
      ...createKnowledgeMock(knowledge, delay),
      index: async () => {
        await delay();
        const { effective, available, reason } = embeddingStatus();
        const total = knowledge.length;
        return { model: effective.model, total, indexed: available ? total : 0, running: false, available, reason };
      },
      search: async () => { await delay(); return []; },
    },
    skills: createSkillsMock(mockPlugins, mockSkillRows),
    plugins: createPluginsMock(mockPlugins, mockSkillRows),
  };
}

const LIVE_RUN_STATUSES: Run['status'][] = ['queued', 'running', 'paused'];

function recentRuns(db: ReturnType<typeof makeFixtures>, limit: number): RecentRun[] {
  const rows: RecentRun[] = [];
  for (const run of db.runs) {
    if (run.kind === 'planning') continue;
    const session = db.sessions.find((s) => s.id === run.sessionId);
    if (!session) continue;
    const at = new Date(new Date(run.startedAt).getTime() + run.elapsedSec * 1000).toISOString();
    rows.push({ ...structuredClone(run), sessionName: session.name, lastActivityAt: at });
  }
  const live = (r: Run) => (LIVE_RUN_STATUSES.includes(r.status) ? 0 : 1);
  rows.sort(
    (a, b) =>
      live(a) - live(b) ||
      b.lastActivityAt.localeCompare(a.lastActivityAt) ||
      b.startedAt.localeCompare(a.startedAt),
  );
  return rows.slice(0, limit);
}

async function setRunStatus(
  db: ReturnType<typeof makeFixtures>,
  id: string,
  status: Run['status'],
  changed: () => void,
): Promise<Run> {
  await delay(120);
  const run = db.runs.find((r) => r.id === id);
  if (!run) throw new Error(`run ${id} not found`);
  const at = Date.now();
  if (status === 'running') {
    run.activeSince ??= new Date(at).toISOString();
  } else if (run.activeSince) {
    run.elapsedSec += Math.max(0, Math.floor((at - Date.parse(run.activeSince)) / 1000));
    run.activeSince = null;
  }
  run.status = status;
  changed();
  return structuredClone(run);
}
