import type {
  ChatMessage,
  FileMeta,
  Finding,
  Host,
  ID,
  Listener,
  LootItem,
  Proxy,
  VpnProfile,
  ProxyEntry,
  Report,
  Run,
  Server,
  Session,
  Shell,
} from '../types';

export type MockProxyEntry = ProxyEntry & { sessionId: ID };

export interface Fixtures {
  sessions: Session[];
  runs: Run[];
  findings: Finding[];
  shells: Shell[];
  listeners: Listener[];
  proxy: MockProxyEntry[];
  hosts: Host[];
  coverage: { hostId: string; tool: string; hits: number; lastTested: string }[];
  loot: LootItem[];
  chat: ChatMessage[];
  servers: Server[];
  proxies: Proxy[];
  vpnProfiles: VpnProfile[];
  reports: Report[];
  files: FileMeta[];
}

/** Builds a fresh dataset for the mock client. */
export function makeFixtures(): Fixtures {
  const s1 = 'ses-acme';
  const runId = 'run-acme-1';
  const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();

  const sessions: Session[] = [
    {
      id: s1,
      name: 'ACME External Q3',
      client: 'ACME Corp',
      kind: 'network',
      scope: ['*.acme-corp.io'],
      targets: ['https://app.acme-corp.io'],
      exclusions: [],
      status: 'active',
      roe: 'Production in scope, no DoS. Testing window 09:00-18:00 UTC.',
      createdAt: minutesAgo(180),
      lastActiveAt: minutesAgo(1),
      activeRunId: runId,
      serverId: 'srv-1',
      servers: [
        { serverId: 'srv-1', role: 'execution' },
        { serverId: 'srv-2', role: 'pivot' },
      ],
      noiseProfile: 'balanced',
      interceptionMode: 'autonomous',
      findingsCount: 30,
      severityCounts: { critical: 2, high: 5, medium: 8, low: 3, info: 12 },
    },
    {
      id: 'ses-globex',
      name: 'Globex Internal Netpen',
      client: 'Globex',
      kind: 'network',
      scope: ['10.0.0.0/16'],
      targets: ['10.0.0.0/16'],
      exclusions: [],
      status: 'active',
      createdAt: minutesAgo(4320),
      lastActiveAt: minutesAgo(21),
      serverId: 'srv-2',
      servers: [{ serverId: 'srv-2', role: 'execution' }],
      noiseProfile: 'quiet',
      interceptionMode: 'autonomous',
      findingsCount: 11,
      severityCounts: { critical: 1, high: 3, medium: 4, low: 2, info: 1 },
    },
    {
      id: 'ses-lame',
      name: 'Lame (Hack The Box)',
      client: 'Hack The Box',
      kind: 'network',
      scope: ['10.10.10.3'],
      targets: ['10.10.10.3'],
      exclusions: [],
      status: 'planning',
      roe: 'Lab machine. Anything goes on 10.10.10.3, nothing else on the VPN.',
      brief: 'Retired Hack The Box machine. Get the user and root flags. Start with the exposed services.',
      createdAt: minutesAgo(6),
      lastActiveAt: minutesAgo(3),
      activeRunId: 'run-lame-plan',
      vpnProfileId: 'vpn-1',
      servers: [],
      noiseProfile: 'aggressive',
      interceptionMode: 'autonomous',
      findingsCount: 0,
      severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    },
    {
      id: 'ses-initech',
      name: 'Initech Bug Bounty',
      client: 'Initech',
      kind: 'network',
      scope: ['*.initech.com'],
      targets: ['https://portal.initech.com'],
      exclusions: [],
      status: 'archived',
      createdAt: minutesAgo(20160),
      lastActiveAt: minutesAgo(19905),
      servers: [],
      noiseProfile: 'aggressive',
      interceptionMode: 'autonomous',
      findingsCount: 6,
      severityCounts: { critical: 0, high: 1, medium: 2, low: 2, info: 1 },
    },
  ];

  const runs: Run[] = [
    {
      id: 'run-lame-plan',
      sessionId: 'ses-lame',
      name: 'Planning',
      kind: 'planning',
      status: 'planning',
      phase: 'Planning',
      startedAt: minutesAgo(6),
      elapsedSec: 0,
      tokens: 18_400,
      costUsd: 0.04,
      model: 'kimi-k3',
    },
    {
      id: runId,
      sessionId: s1,
      name: 'Full web assessment',
      status: 'running',
      phase: 'Exploitation',
      startedAt: minutesAgo(73),
      elapsedSec: 73 * 60,
      activeSince: minutesAgo(0),
      tokens: 4_810_000,
      costUsd: 6.2,
      model: 'kimi-k3',
      budgetTokens: 20_000_000,
      plan: [
        { id: 't1', title: 'Map subdomains and endpoints', status: 'done', note: '18 subdomains, 240 endpoints' },
        { id: 't2', title: 'Confirm SQL injection on /api/v2/search', status: 'in_progress', note: 'sqlmap running against the q parameter' },
        { id: 't3', title: 'Test JWT handling on /oauth/token', status: 'in_progress' },
        { id: 't4', title: 'Check object references on /api/v2/users', status: 'pending' },
        { id: 't5', title: 'Brute force the admin login', status: 'dropped', note: 'Rate limited after 5 attempts, out of scope' },
      ],
    },
    {
      id: 'run-globex-1',
      sessionId: 'ses-globex',
      name: 'Internal sweep',
      status: 'running',
      phase: 'Reconnaissance',
      startedAt: minutesAgo(22),
      elapsedSec: 22 * 60,
      activeSince: minutesAgo(0),
      tokens: 900_000,
      costUsd: 1.1,
      model: 'deepseek-v4-pro',
    },
    {
      id: 'run-initech-1',
      sessionId: 'ses-initech',
      name: 'Portal recon',
      status: 'completed',
      phase: 'Reporting',
      startedAt: minutesAgo(20000),
      elapsedSec: 95 * 60,
      tokens: 2_300_000,
      costUsd: 2.9,
      model: 'kimi-k3',
    },
  ];

  const findings: Finding[] = [
    { id: 'RC-001', sessionId: s1, runId, title: 'SQL injection (error-based to union)', severity: 'critical', cvss: 9.8, cwe: 'CWE-89', location: '/api/v2/search', status: 'verified', description: 'The q parameter is concatenated directly into a SQL query, allowing error-based and UNION extraction.', evidenceRequest: "GET /api/v2/search?q=1' AND (SELECT 1 FROM(SELECT COUNT(*),CONCAT(version(),0x3a,FLOOR(RAND()*2))x FROM information_schema.tables GROUP BY x)a)-- -", evidenceResponse: 'HTTP/1.1 500 Internal Server Error\nDuplicate entry \'8.0.36:1\' for key <version leaked>', remediation: 'Use parameterized queries for q. Apply least-privilege DB grants and a WAF rule.', verificationMethod: 'data_extracted', createdAt: minutesAgo(1) },
    { id: 'RC-002', sessionId: s1, runId, title: 'Auth bypass via JWT alg confusion', severity: 'critical', cvss: 9.1, cwe: 'CWE-347', location: '/oauth/token', status: 'verified', remediation: 'Pin allowed algorithms, reject alg=none, verify with server public keys only.', createdAt: minutesAgo(9) },
    { id: 'RC-006', sessionId: s1, runId, title: "IDOR: read other users' orders", severity: 'high', cvss: 8.2, cwe: 'CWE-639', location: '/api/v2/orders/{id}', status: 'verified', createdAt: minutesAgo(15) },
    { id: 'RC-011', sessionId: s1, runId, title: 'SSRF via webhook URL', severity: 'high', cvss: 7.5, cwe: 'CWE-918', location: '/api/v2/hooks', status: 'candidate', createdAt: minutesAgo(20) },
    { id: 'RC-014', sessionId: s1, runId, title: 'Reflected XSS in search echo', severity: 'medium', cvss: 5.4, cwe: 'CWE-79', location: '/search?q=', status: 'verified', createdAt: minutesAgo(25) },
    { id: 'RC-021', sessionId: s1, runId, title: 'Verbose error stack traces', severity: 'low', cvss: 3.1, location: '/api/*', status: 'candidate', createdAt: minutesAgo(30) },
    { id: 'RC-025', sessionId: s1, runId, title: 'Missing HSTS header on portal', severity: 'low', cvss: 3.7, location: 'https://app.acme-corp.io', status: 'fixed', description: 'Strict-Transport-Security was absent on the root login response and has since been enabled.', remediation: 'Send Strict-Transport-Security with max-age=31536000; includeSubDomains.', createdAt: minutesAgo(45) },
    { id: 'RC-026', sessionId: s1, runId, title: 'Server version banner exposed', severity: 'info', cvss: 0.0, location: 'https://app.acme-corp.io', status: 'accepted_risk', description: 'The nginx version header is intentionally retained for internal monitoring compatibility.', createdAt: minutesAgo(60) },
  ];

  const shells: Shell[] = [
    { id: 'sh-nmap', sessionId: s1, kind: 'tool', label: 'nmap', status: 'idle', pty: false, buffer: '' },
    { id: 'sh-sqlmap', sessionId: s1, kind: 'tool', label: 'sqlmap', status: 'running', pty: false, buffer: '' },
    { id: 'sh-kali', sessionId: s1, kind: 'interactive', label: 'shell@kali', status: 'idle', pty: true, buffer: '' },
    { id: 'sh-rev3', sessionId: s1, kind: 'reverse', label: 'revsh 10.0.3.9:4444', status: 'running', host: 'web-01.internal.acme-corp.io', remoteAddr: '10.0.3.9:51422', pty: true, buffer: '' },
  ];

  const listeners: Listener[] = [
    { id: 'ls-1', sessionId: s1, kind: 'tls', bind: '0.0.0.0:4444', status: 'listening', sessions: 1 },
  ];

  const proxy: MockProxyEntry[] = [
    { id: '1042', sessionId: s1, method: 'GET', url: "/api/v2/search?q=1'", status: 500, length: '1.2k', ts: minutesAgo(1) },
    { id: '1041', sessionId: s1, method: 'POST', url: '/oauth/token', status: 200, length: '842', ts: minutesAgo(2) },
    { id: '1039', sessionId: s1, method: 'GET', url: '/api/v2/orders/1007', status: 403, length: '96', ts: minutesAgo(3) },
    { id: '1036', sessionId: s1, method: 'GET', url: '/api/v2/orders/1008', status: 200, length: '1.9k', ts: minutesAgo(4) },
  ];

  const hosts: Host[] = [
    { id: 'h1', sessionId: s1, host: 'app.acme-corp.io', ip: '203.0.113.24', ports: [{ port: 443, service: 'https', version: 'nginx 1.25.3' }, { port: 8443, service: 'https-alt', version: 'Express' }], tech: ['nginx', 'Node.js', 'React'], source: 'nmap' },
    { id: 'h2', sessionId: s1, host: 'api.acme-corp.io', ip: '203.0.113.25', ports: [{ port: 443, service: 'https' }], tech: ['Kong', 'PostgreSQL'], source: 'subfinder' },
    { id: 'h3', sessionId: s1, host: 'admin.acme-corp.io', ip: '203.0.113.26', ports: [{ port: 443, service: 'https' }], tech: ['nginx'], source: 'subfinder' },
    { id: 'h4', sessionId: s1, host: 'web-01.internal.acme-corp.io', ip: '10.0.3.9', ports: [{ port: 22, service: 'ssh', version: 'OpenSSH 9.6' }, { port: 80, service: 'http' }], tech: ['Apache'], source: 'reverse-shell' },
  ];

  const coverage: Fixtures['coverage'] = [
    { hostId: 'h1', tool: 'nmap', hits: 2, lastTested: minutesAgo(38) },
    { hostId: 'h1', tool: 'sqlmap', hits: 5, lastTested: minutesAgo(4) },
    { hostId: 'h2', tool: 'httpx', hits: 3, lastTested: minutesAgo(21) },
    { hostId: 'h4', tool: 'nmap', hits: 1, lastTested: minutesAgo(9) },
  ];

  const loot: LootItem[] = [
    { id: 'l1', sessionId: s1, kind: 'credential', label: 'admin@acme-corp.io', value: 'Spr1ng2026!', source: 'users_dump.csv', ts: minutesAgo(5) },
    { id: 'l2', sessionId: s1, kind: 'hash', label: 'svc_deploy', value: '$2b$12$e9Xk...', source: 'acme_prod.users', ts: minutesAgo(8) },
    { id: 'l3', sessionId: s1, kind: 'token', label: 'forged JWT (admin)', value: 'eyJhbGciOiJub25lIn0...', source: '/oauth/token', ts: minutesAgo(12) },
    { id: 'l4', sessionId: s1, kind: 'file', label: 'users_dump.csv', value: '1284 rows', source: 'web-01', ts: minutesAgo(3) },
  ];

  const lameValues = {
    name: 'Lame (Hack The Box)',
    client: 'Hack The Box',
    kind: 'network' as const,
    source: '',
    scope: ['10.10.10.3'],
    targets: ['10.10.10.3'],
    exclusions: [],
    serverId: '',
    proxyId: '',
    vpnProfileId: 'vpn-1',
    servers: [],
    provider: '',
    model: '',
    noiseProfile: 'aggressive' as const,
    interceptionMode: 'autonomous' as const,
    roe: 'Lab machine. Anything goes on 10.10.10.3, nothing else on the VPN.',
    brief: 'Retired Hack The Box machine. Get the user and root flags. Start with the exposed services.',
  };
  const chat: ChatMessage[] = [
    { id: 'cp1', runId: 'run-lame-plan', role: 'operator', text: 'Hack The Box machine Lame at 10.10.10.3. I want user and root.', ts: minutesAgo(6) },
    {
      id: 'cp2',
      runId: 'run-lame-plan',
      role: 'assistant',
      text: '10.10.10.3 is only reachable through the Hack The Box VPN, so I picked your HackTheBox EU profile. It is a lab machine, so I set the noise profile to aggressive.',
      ts: minutesAgo(5),
    },
    { id: 'cp3', runId: 'run-lame-plan', role: 'assistant', text: '', card: { type: 'settings', values: { ...lameValues, noiseProfile: 'balanced' }, changed: [] }, ts: minutesAgo(5) },
    { id: 'cp4', runId: 'run-lame-plan', role: 'operator', text: 'Only that box, nothing else on the VPN.', ts: minutesAgo(4) },
    { id: 'cp5', runId: 'run-lame-plan', role: 'assistant', text: '', card: { type: 'settings', values: lameValues, changed: ['noiseProfile', 'roe'] }, ts: minutesAgo(4) },
    { id: 'cp6', runId: 'run-lame-plan', role: 'assistant', text: 'Scope is limited to 10.10.10.3. Start the run when you are ready.', ts: minutesAgo(4) },
    { id: 'c1', runId, role: 'operator', text: 'Focus on the auth surface first.', ts: minutesAgo(40) },
    { id: 'c2', runId, role: 'assistant', text: 'Understood. auth-tester is probing /oauth/token for alg-confusion, and recon handed off 6 auth-gated endpoints.', ts: minutesAgo(39) },
    {
      id: 'c3',
      runId,
      role: 'operator',
      text: 'This is the admin login the client sent us. Does the build number tell you anything?',
      attachments: [
        { fileId: 'file-op-shot', filename: 'admin-login.png', contentType: 'image/png', size: 5351, kind: 'image', inline: true },
      ],
      ts: minutesAgo(30),
    },
    {
      id: 'c4',
      runId,
      role: 'assistant',
      text: 'Build 1187 is the release before the session fixation fix, and debug mode is on. auth-tester will try the default admin credentials first.',
      ts: minutesAgo(29),
    },
    {
      id: 'c5',
      runId,
      role: 'operator',
      text: 'Skip the password spraying for now, the client asked us not to lock accounts.',
      attachments: [
        {
          fileId: 'file-op-voice',
          filename: 'voice-message.wav',
          contentType: 'audio/wav',
          size: 12844,
          kind: 'audio',
          inline: true,
          voice: true,
          durationMs: 1600,
          transcript: 'Skip the password spraying for now, the client asked us not to lock accounts.',
          transcribedBy: 'openai/gpt-4o-mini-transcribe',
        },
      ],
      ts: minutesAgo(25),
    },
    {
      id: 'c6',
      runId,
      role: 'assistant',
      text: 'The admin console accepts admin with the default password. This is the page after signing in.',
      attachments: [
        { fileId: 'file-agent-shot', filename: 'shot-8f2c1a.png', contentType: 'image/png', size: 5351, kind: 'image', inline: true },
        { fileId: 'file-agent-dump', filename: 'users.sql', contentType: 'application/sql', size: 48213, kind: 'file', inline: false },
      ],
      ts: minutesAgo(20),
    },
  ];

  const servers: Server[] = [
    { id: 'srv-1', name: 'redcell-ops-1', host: 'ops1.redcell.sh', username: 'root', ip: '203.0.113.10', region: 'eu-central', status: 'connected', cpu: 8, ramGb: 16, runningSessions: 1, createdAt: minutesAgo(5000) },
    { id: 'srv-2', name: 'redcell-ops-2', host: 'ops2.redcell.sh', username: 'root', ip: '198.51.100.4', region: 'us-east', status: 'connected', cpu: 4, ramGb: 8, runningSessions: 1, createdAt: minutesAgo(4000) },
    { id: 'srv-3', name: 'burner-uk', host: '10.8.0.3', username: 'ubuntu', region: 'uk-south', status: 'offline', cpu: 2, ramGb: 4, runningSessions: 0, createdAt: minutesAgo(600) },
  ];

  const proxies: Proxy[] = [
    { id: 'px-1', label: 'residential-eu-1', url: 'http://eu1.proxy.pool:8080', kind: 'http', status: 'healthy', latencyMs: 84, lastCheck: minutesAgo(2) },
    { id: 'px-2', label: 'residential-us-1', url: 'socks5://us1.proxy.pool:1080', kind: 'socks5', status: 'healthy', latencyMs: 121, lastCheck: minutesAgo(2) },
    { id: 'px-3', label: 'burner-1', url: 'http://10.8.0.9:3128', kind: 'http', status: 'dead', lastCheck: minutesAgo(15) },
  ];

  const files: FileMeta[] = [
    {
      id: 'file-apk',
      sessionId: s1,
      filename: 'acme-mobile.apk',
      kind: 'assessment',
      contentType: 'application/vnd.android.package-archive',
      size: 8_421_120,
      visibility: 'private',
      source: 'operator',
      createdAt: minutesAgo(175),
    },
    { id: 'file-op-shot', sessionId: s1, filename: 'admin-login.png', kind: 'chat', contentType: 'image/png', size: 5351, visibility: 'private', source: 'operator', createdAt: minutesAgo(30) },
    { id: 'file-op-voice', sessionId: s1, filename: 'voice-message.wav', kind: 'voice', contentType: 'audio/wav', size: 12844, visibility: 'private', source: 'operator', createdAt: minutesAgo(25) },
    { id: 'file-agent-shot', sessionId: s1, filename: 'shot-8f2c1a.png', kind: 'screenshot', contentType: 'image/png', size: 5351, visibility: 'private', source: 'agent', findingId: 'RC-001', createdAt: minutesAgo(20) },
    { id: 'file-agent-dump', sessionId: s1, filename: 'users.sql', kind: 'artifact', contentType: 'application/sql', size: 48213, visibility: 'private', source: 'agent', findingId: 'RC-001', createdAt: minutesAgo(20) },
  ];
  const emptySummary = {
    inline: [],
    hasInlineCerts: false,
    needsCredentials: false,
    redirectGateway: false,
    fullTunnel: false,
    routes: [],
    addresses: [],
    allowedIps: [],
    dns: [],
    hasPresharedKey: false,
    keepalive: false,
    warnings: [],
  };
  const vpnProfiles: VpnProfile[] = [
    {
      id: 'vpn-1',
      name: 'HackTheBox EU',
      kind: 'openvpn',
      hasPassword: false,
      summary: {
        ...emptySummary,
        remoteHost: 'edge-eu-free-1.hackthebox.eu',
        remotePort: 1337,
        protocol: 'udp',
        remotes: 1,
        inline: ['ca', 'cert', 'key', 'tls-auth'],
        hasInlineCerts: true,
      },
      status: 'connected',
      lastCheck: minutesAgo(30),
      tunnelIp: '10.10.14.7',
      routes: ['10.10.10.0/23', '10.129.0.0/16'],
      sessions: 0,
      connectedSessions: [],
      createdAt: minutesAgo(3000),
    },
    {
      id: 'vpn-2',
      name: 'Lab WireGuard',
      kind: 'wireguard',
      hasPassword: false,
      summary: {
        ...emptySummary,
        remoteHost: '198.51.100.7',
        remotePort: 51820,
        protocol: 'udp',
        peers: 1,
        addresses: ['10.66.0.2/32'],
        allowedIps: ['10.66.0.0/24'],
        warnings: ["Removed 'PostUp': commands never run."],
      },
      status: 'unchecked',
      routes: [],
      sessions: 0,
      connectedSessions: [],
      createdAt: minutesAgo(900),
    },
  ];
  return { sessions, runs, findings, shells, listeners, proxy, hosts, coverage, loot, chat, servers, proxies, vpnProfiles, reports: [], files };
}

/** Terminal output lines for the mock shell stream, by shell kind. */
export function shellLines(kind: Shell['kind']): string[] {
  if (kind === 'reverse') {
    return [
      'root@web-01:/var/www/app# ls -la',
      'total 48  drwxr-xr-x 6 www-data www-data 4096 config/',
      'root@web-01:/var/www/app# cat /etc/passwd | grep -i sql',
      'mysql:x:114:120:MySQL Server,,,:/nonexistent:/bin/false',
      'root@web-01:/var/www/app# id',
      'uid=0(root) gid=0(root) groups=0(root)',
    ];
  }
  if (kind === 'tool') {
    return [
      '[INFO] testing connection to the target URL',
      "[INFO] parameter 'q' is 'MySQL error-based' injectable",
      '[INFO] fetching database names',
      'available databases [4]: acme_prod, information_schema, mysql, sys',
      '[INFO] fetching tables for database: acme_prod',
    ];
  }
  return [
    'operator@kali:~/sessions/acme$ ls loot/',
    'creds.txt  users_dump.csv  jwt_forged.txt  subdomains.txt',
    'operator@kali:~/sessions/acme$ wc -l loot/users_dump.csv',
    '1284 loot/users_dump.csv',
  ];
}
