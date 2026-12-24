import type { Agent, AgentGraph } from '../types';

const RUN_ID = 'run-acme-1';
const ROOT_ID = 'ag-orch';
const MIN = 60_000;
const ACTION_MS = 7_000;
const HANDOVER_MS = 45_000;

type Finished = [name: string, objectiveId: string | null, objective: string, minutes: number, calls: number, findings: number, outcome: string, failed?: 'failed'];

interface Live {
  id: string;
  name: string;
  objectiveId: string | null;
  objective: string;
  calls: number;
  findings: number;
  actions: string[];
  outcome: string;
}

const ROUNDS: Array<[startedMinutesAgo: number, agents: Finished[]]> = [
  [72, [
    ['recon', 't1', 'Enumerate subdomains of acme-corp.io from certificate logs and passive DNS', 6, 34, 1, '18 subdomains, 11 of them resolve'],
    ['port-scanner', 't1', 'Scan the resolved hosts for open TCP ports and identify the services', 9, 12, 0, '3 hosts expose 22, 80 and 443'],
    ['tech-profiler', 't1', 'Fingerprint the web stack behind app.acme-corp.io', 4, 9, 1, 'nginx 1.24, Express, MySQL 8.0.36'],
  ]],
  [62, [
    ['content-mapper', 't1', 'Discover hidden paths and API routes under /api/v2', 8, 41, 2, '240 endpoints, 31 without authentication'],
    ['js-reviewer', 't1', 'Read the front-end bundles for endpoints, keys and debug flags', 6, 18, 1, 'Source maps are public'],
    ['cors-checker', null, 'Check the CORS policy of the API for credentialed wildcard origins', 3, 11, 1, 'Reflects any origin with credentials'],
    ['tls-checker', null, 'Review the TLS configuration of every public host', 3, 5, 1, 'TLS 1.0 still enabled on legacy.acme-corp.io'],
    ['dns-review', null, 'Check the DNS records for dangling names that could be taken over', 4, 10, 0, 'No dangling records'],
  ]],
  [52, [
    ['sqli-search', 't2', 'Test the q parameter of /api/v2/search for SQL injection', 7, 22, 1, 'Error based injection confirmed'],
    ['xss-search', null, 'Test the search results page for reflected cross-site scripting', 5, 19, 1, 'Reflected in the results heading'],
    ['ssti-templates', null, 'Test the email template preview for server-side template injection', 4, 16, 0, 'Input is escaped, nothing exploitable'],
    ['upload-tester', null, 'Try to upload an executable file through the avatar form', 6, 24, 0, 'Content type and extension are both checked'],
    ['redirect-checker', null, 'Check the login return URL for an open redirect', 2, 8, 1, 'Open redirect through a double slash'],
    ['ssrf-webhooks', null, 'Test the webhook URL field for server-side request forgery', 6, 21, 1, 'Reaches the metadata service'],
    ['graphql-probe', null, 'Look for a GraphQL endpoint and test introspection', 2, 7, 0, 'No GraphQL endpoint found'],
    ['headers-review', null, 'Review the security headers of the main application', 2, 4, 2, 'No CSP and no HSTS'],
    ['rate-limits', null, 'Measure the rate limits on login and password reset', 4, 30, 1, 'Password reset is not limited'],
  ]],
  [39, [
    ['admin-login', 't5', 'Try default credentials on the admin login', 3, 6, 0, 'The admin host blocked this address after 5 attempts', 'failed'],
    ['session-review', 't3', 'Review session cookies and logout behaviour', 5, 17, 2, 'Sessions survive logout'],
    ['reset-flow', 't3', 'Test the password reset flow for token reuse and host header poisoning', 6, 20, 1, 'Reset links follow the Host header'],
    ['dir-listing', null, 'Check static hosts for directory listings and backups', 3, 12, 1, 'A database backup is readable on the static host'],
  ]],
  [28, [
    ['sqli-schema', 't2', 'Map the database schema through the search injection', 6, 26, 0, '4 databases, users table has 1284 rows'],
    ['jwt-inspect', 't3', 'Collect tokens from /oauth/token and inspect how they are signed', 5, 13, 1, 'Signed with HS256 and a short secret'],
    ['backup-review', null, 'Search the exposed backup for credentials', 4, 10, 1, 'Database and SMTP passwords in plain text'],
    ['smtp-check', null, 'Check whether the mail server relays messages for outside senders', 3, 6, 0, 'Relaying is refused'],
  ]],
  [17, [
    ['cred-check', null, 'Check whether the passwords from the backup still work over SSH', 4, 7, 1, 'The deploy account still accepts its password'],
    ['user-api', 't4', 'List the object references exposed by /api/v2/users', 6, 23, 0, '37 endpoints take a numeric id'],
    ['metadata-reader', null, 'Read the cloud metadata through the webhook request forgery', 5, 15, 1, 'Temporary role credentials returned'],
  ]],
];

const LIVE: Live[] = [
  {
    id: 'ag-cache', name: 'cache-poison', objectiveId: null, calls: 9, findings: 0,
    objective: 'Test the CDN for cache poisoning through unkeyed headers',
    actions: ['curl -H "X-Forwarded-Host: probe.test" /', 'comparing cached and fresh responses', 'curl -I /static/app.js?cb=81'],
    outcome: 'The cache key includes every header that was tried',
  },
  {
    id: 'ag-auth', name: 'auth-tester', objectiveId: 't3', calls: 19, findings: 1,
    objective: 'Test JWT handling on /oauth/token for algorithm confusion and weak secrets',
    actions: ['jwt_tool: signing with alg none', 'hashcat -m 16500 token.txt wordlist.txt', 'replaying a forged token against /api/v2/me'],
    outcome: 'Forged tokens are accepted for any account',
  },
  {
    id: 'ag-web', name: 'web-exploit', objectiveId: 't2', calls: 27, findings: 1,
    objective: 'Confirm the SQL injection on /api/v2/search and prove its impact with one row',
    actions: ['sqlmap --batch -p q /api/v2/search', 'sqlmap --technique=U --columns -T users', 'reading one row from acme_prod.users'],
    outcome: 'One row read from the users table as proof',
  },
  {
    id: 'ag-next-1', name: 'role-check', objectiveId: 't4', calls: 1, findings: 0,
    objective: 'Call the admin API with a standard user token',
    actions: ['curl /api/v2/admin/users', 'curl -X PUT /api/v2/admin/roles/3', 'comparing responses for both roles'],
    outcome: 'Two admin routes do not check the role',
  },
  {
    id: 'ag-next-2', name: 'log4j-check', objectiveId: null, calls: 1, findings: 0,
    objective: 'Check the reporting service for vulnerable logging libraries',
    actions: ['nuclei -tags log4j -u reports.acme-corp.io', 'watching for a callback on the listener'],
    outcome: 'No callback received',
  },
  {
    id: 'ag-next-3', name: 'cloud-roles', objectiveId: null, calls: 1, findings: 0,
    objective: 'List what the leaked role credentials can read',
    actions: ['aws sts get-caller-identity', 'aws s3 ls', 'aws iam list-attached-role-policies'],
    outcome: 'Read access to two storage buckets',
  },
  {
    id: 'ag-next-4', name: 'mass-assign', objectiveId: 't4', calls: 1, findings: 0,
    objective: 'Test the profile update endpoint for mass assignment',
    actions: ['curl -X PATCH /api/v2/me -d role=admin', 'curl -X PATCH /api/v2/me -d credits=9999'],
    outcome: '',
  },
  {
    id: 'ag-next-5', name: 'bucket-review', objectiveId: null, calls: 1, findings: 0,
    objective: 'Look for personal data in the readable storage buckets',
    actions: ['aws s3 ls s3://acme-exports --recursive', 'sampling 5 objects from acme-exports'],
    outcome: '',
  },
  {
    id: 'ag-next-6', name: 'pivot-scout', objectiveId: null, calls: 1, findings: 0,
    objective: 'Map the internal network that is reachable from web-01',
    actions: ['ip route', 'nmap -sn 10.0.3.0/24', 'nmap -sV 10.0.3.9'],
    outcome: '',
  },
];

const FIRST_LIVE = 3;

const at = (ms: number) => new Date(ms).toISOString();

export function mockAgentGraph(runId: string, base: number, now: number): AgentGraph {
  if (runId !== RUN_ID) return { nodes: [], edges: [] };
  const node = (id: string, name: string, extra: Partial<Agent>): Agent => ({
    id, runId, name, role: 'executor', status: 'done', parentId: ROOT_ID, action: '', calls: 0, ...extra,
  });
  const tick = Math.max(0, Math.floor((now - base) / ACTION_MS));
  const handovers = Math.min(LIVE.length - FIRST_LIVE, Math.max(0, Math.floor((now - base) / HANDOVER_MS)));

  const finished = ROUNDS.flatMap(([ago, agents], round) =>
    agents.map(([name, objectiveId, objective, minutes, calls, findings, outcome, failed], i) => {
      const start = base - ago * MIN + i * 4_000;
      return node(name === 'recon' ? 'ag-recon' : `ag-${round + 1}-${i + 1}`, name, {
        status: failed ?? 'done', objectiveId, objective, calls, findingsCount: findings, outcome,
        action: 'report', startedAt: at(start), finishedAt: at(start + minutes * MIN + i * 1_500),
      });
    }));

  const waiting = node('ag-idor', 'idor-hunter', {
    status: 'waiting', objectiveId: 't4', calls: 8, findingsCount: 0,
    objective: 'Check object references on /api/v2/users with a second account',
    action: 'waiting for a valid session cookie', startedAt: at(base - 5 * MIN),
  });

  const live = LIVE.slice(0, FIRST_LIVE + handovers).map((a, i) => {
    const start = i < FIRST_LIVE ? base - 6 * MIN + i * 5_000 : base + (i - FIRST_LIVE + 1) * HANDOVER_MS;
    const ended = i < handovers;
    const end = base + (i + 1) * HANDOVER_MS;
    const steps = Math.max(0, Math.floor(((ended ? end : now) - Math.max(start, base)) / ACTION_MS));
    return node(a.id, a.name, {
      status: ended ? 'done' : 'running', objectiveId: a.objectiveId, objective: a.objective,
      calls: a.calls + steps, findingsCount: a.findings, action: a.actions[steps % a.actions.length] ?? '',
      outcome: ended ? a.outcome : null, startedAt: at(start), finishedAt: ended ? at(end) : null,
    });
  });

  const orchestratorActions = ['reading executor reports', 'updating the plan', 'choosing the next objective'];
  const root = node(ROOT_ID, 'orchestrator', {
    role: 'root', status: 'running', parentId: undefined, calls: 61 + tick,
    action: orchestratorActions[tick % orchestratorActions.length] ?? '', startedAt: at(base - 73 * MIN),
  });

  const nodes = [root, ...finished, waiting, ...live];
  return { nodes, edges: nodes.slice(1).map((n) => ({ from: ROOT_ID, to: n.id })) };
}
