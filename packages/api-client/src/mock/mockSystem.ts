import type { ApiClient } from '../client';
import type { ReleaseNote, UpdateRecord, UpdateStep } from '../types';

const delay = (ms = 140) => new Promise<void>((r) => setTimeout(r, ms));

const STEPS: { key: string; label: string; from: number; to: number }[] = [
  { key: 'files', label: 'Refresh the install files', from: 0, to: 500 },
  { key: 'pull', label: 'Download the new images', from: 500, to: 3000 },
  { key: 'migrate', label: 'Apply database changes', from: 3000, to: 4500 },
  { key: 'restart', label: 'Restart REDCELL', from: 4500, to: 8000 },
];
const DOWN_FROM = 5000;
const DOWN_TO = 8000;

const day = (n: number) => new Date(Date.UTC(2026, 11, 20 - n, 12)).toISOString();

const IMAGES = (v: string, kali: string, mobile: string) => `Container images on GHCR (only versions not already published were pushed this release):

| App | Image | Version |
| --- | --- | --- |
| API | \`ghcr.io/martian56/redcell-api\` | ${v} |
| Worker | \`ghcr.io/martian56/redcell-worker\` | ${v} |
| Web | \`ghcr.io/martian56/redcell-web\` | ${v} |
| Kali | \`ghcr.io/martian56/redcell-kali\` | ${kali} |
| Mobile | \`ghcr.io/martian56/redcell-mobile\` | ${mobile} |
`;

function note(version: string, ago: number, kali: string, changes: string[]): ReleaseNote {
  const tag = `v${version}`;
  const mobile = kali === '1.4.0' ? '1.2.0' : '1.1.0';
  return {
    tag,
    version,
    name: tag,
    publishedAt: day(ago),
    kaliVersion: kali,
    mobileVersion: mobile,
    url: `https://github.com/martian56/redcell/releases/tag/${tag}`,
    body: `${IMAGES(version, kali, mobile)}\n## What's Changed\n${changes.map((c) => `* ${c}`).join('\n')}\n\n**Full Changelog**: https://github.com/martian56/redcell/compare/v0.3.1...${tag}`,
  };
}

const RELEASES: ReleaseNote[] = [
  note('0.3.3', 0, '1.4.0', [
    'feat(web): an Updates page with release notes and update history',
    'fix: keep a finding\'s severity in line with its CVSS score',
    'fix(web): no console error when leaving the Browser panel',
  ]),
  note('0.3.2', 2, '1.3.0', ['fix: start new runs on the session\'s model', 'chore(catalog): sync provider models']),
  note('0.3.1', 4, '1.3.0', ['fix: merge repeated findings of the same weakness into one']),
  note('0.3.0', 6, '1.3.0', ['feat: VPN profiles for sessions (OpenVPN and WireGuard)', 'feat: plan a new session in its chat']),
  note('0.2.4', 9, '1.2.0', ['fix(web): phone session page keeps the chat input above the nav']),
  note('0.2.3', 11, '1.2.0', ['fix: track and remove what a run leaves on the target']),
  note('0.2.2', 13, '1.2.0', ['chore(catalog): sync provider models']),
  note('0.2.1', 15, '1.2.0', ['fix: retest findings with the original request']),
  note('0.2.0', 18, '1.2.0', ['feat: in-app notifications']),
  note('0.1.2', 21, '1.1.0', ['fix: proxy rotation skips dead proxies']),
  note('0.1.1', 24, '1.1.0', ['fix: report PDF table of contents']),
  note('0.1.0', 28, '1.0.0', ['feat: first public release']),
  note('0.0.9', 31, '1.0.0', ['chore: early preview']),
];

export function createMockSystem(): ApiClient['system'] {
  const latest = RELEASES[0]!;
  let installed = '0.3.2';
  let checkedAt = new Date(Date.now() - 7 * 60_000).toISOString();
  let active: { id: string; started: number; startedAt: string; from: string; to: string } | null = null;
  const history: UpdateRecord[] = [
    {
      id: 'upd-1a2b3c4d',
      fromVersion: '0.3.1',
      toVersion: '0.3.2',
      startedBy: 'admin',
      status: 'succeeded',
      error: null,
      steps: STEPS.map((s) => ({ key: s.key, label: s.label, state: 'done' })),
      startedAt: day(2),
      finishedAt: day(2),
    },
    {
      id: 'upd-5e6f7a8b',
      fromVersion: '0.3.1',
      toVersion: '0.3.2',
      startedBy: 'admin',
      status: 'failed',
      error: 'Download the new images failed.\nError response from daemon: Get "https://ghcr.io/v2/": net/http: TLS handshake timeout',
      steps: [
        { key: 'files', label: 'Refresh the install files', state: 'done' },
        { key: 'pull', label: 'Download the new images', state: 'failed' },
        { key: 'migrate', label: 'Apply database changes', state: 'pending' },
        { key: 'restart', label: 'Restart REDCELL', state: 'pending' },
      ],
      startedAt: day(3),
      finishedAt: day(3),
    },
  ];

  const updateAvailable = () => installed !== latest.version;

  const steps = (elapsed: number): UpdateStep[] =>
    STEPS.map((s) => ({
      key: s.key,
      label: s.label,
      state: elapsed >= s.to ? 'done' : elapsed >= s.from ? 'active' : 'pending',
    }));

  const settle = () => {
    if (!active) return;
    const elapsed = Date.now() - active.started;
    if (elapsed < DOWN_TO) return;
    installed = active.to;
    history.unshift({
      id: active.id,
      fromVersion: active.from,
      toVersion: active.to,
      startedBy: 'admin',
      status: 'succeeded',
      error: null,
      steps: steps(elapsed),
      startedAt: active.startedAt,
      finishedAt: new Date().toISOString(),
    });
    active = null;
  };

  const restarting = () => {
    if (!active) return false;
    const elapsed = Date.now() - active.started;
    return elapsed >= DOWN_FROM && elapsed < DOWN_TO;
  };

  const offline = () => {
    if (restarting()) throw Object.assign(new Error('502 Bad Gateway'), { status: 502 });
  };

  const info = () => ({
    current: installed,
    latest: latest.tag,
    updateAvailable: updateAvailable(),
    checkedAt,
    error: null,
    releases: RELEASES,
  });

  return {
    async health() {
      return { status: 'ok', checks: { db: 'ok', redis: 'ok', storage: 'ok' } };
    },
    async version() {
      await delay();
      offline();
      settle();
      return { current: installed, latest: latest.tag, updateAvailable: updateAvailable(), checkedAt };
    },
    async update() {
      await delay(300);
      settle();
      if (active) throw Object.assign(new Error('409 Conflict'), { status: 409, detail: 'An update is already in progress.' });
      const id = `upd-${Math.random().toString(16).slice(2, 10).padEnd(8, '0')}`;
      active = { id, started: Date.now(), startedAt: new Date().toISOString(), from: installed, to: latest.version };
      return { started: true, id, detail: 'Update started (mock).' };
    },
    async capabilities() {
      await delay();
      return {
        host: {
          dockerReachable: true, os: 'Ubuntu 26.04.1 LTS', osType: 'linux',
          kernel: '7.0.0-30-generic', arch: 'x86_64', cpus: 2, ramGb: 3.7,
        },
        features: {
          live_execution: { available: true, reason: 'Docker is reachable on the deployment host' },
          reverse_shell_catch: { available: true, reason: 'native Linux Docker host' },
          network_pivot: { available: true, reason: 'native Linux Docker host' },
          dynamic_mobile: { available: true, reason: 'runs the app live on this host with redroid (requires the binder kernel module on the host)' },
          self_update: { available: true, reason: 'The API can start the updater container on this host.' },
        },
      };
    },
    async releases() {
      await delay();
      offline();
      settle();
      return info();
    },
    async checkReleases() {
      await delay(600);
      offline();
      settle();
      checkedAt = new Date().toISOString();
      return info();
    },
    async updateChecks() {
      await delay();
      offline();
      settle();
      const noUpdater = globalThis.localStorage?.getItem('rc-mock-no-updater') === '1';
      return {
        canUpdate: !active && !noUpdater,
        selfUpdate: !noUpdater,
        reason: noUpdater
          ? 'In-app update is off on this install because REDCELL_COMPOSE_DIR is not set.'
          : active
            ? 'An update is already in progress.'
            : 'The API can start the updater container on this host.',
        manualCommand: 'cd /opt/redcell\ngit pull\ndocker compose pull\ndocker compose up -d',
        target: latest.tag,
        checks: [
          { key: 'runs', level: 'warn', title: '1 run in progress', detail: 'The worker restarts during the update, so running work stops. Finish or stop it first.' },
          { key: 'disk', level: 'ok', title: '38.2 GB free', detail: 'Enough room to download the new images.' },
          { key: 'migration', level: 'warn', title: 'Includes 1 database migration', detail: 'The database is upgraded during the update. Take a backup first, since going back to the old version afterwards is not automatic.' },
        ],
      };
    },
    async updateStatus() {
      await delay();
      offline();
      settle();
      if (active) {
        return {
          current: installed,
          update: {
            id: active.id,
            fromVersion: active.from,
            toVersion: active.to,
            startedBy: 'admin',
            status: 'running',
            error: null,
            steps: steps(Date.now() - active.started),
            startedAt: active.startedAt,
            finishedAt: null,
          },
        };
      }
      return { current: installed, update: history[0] ?? null };
    },
    async updateHistory() {
      await delay();
      offline();
      settle();
      return history;
    },
    async kali() {
      await delay();
      return {
        image: 'ghcr.io/martian56/redcell-kali:latest',
        inUse: '1.3.0',
        expected: installed === latest.version ? '1.4.0' : '1.3.0',
        latestReleaseExpects: latest.kaliVersion ?? null,
        differs: installed === latest.version,
        pullCommand: 'docker pull ghcr.io/martian56/redcell-kali:latest',
        detail: '',
      };
    },
    async mobile() {
      await delay();
      return {
        image: 'ghcr.io/martian56/redcell-mobile:latest',
        inUse: '1.1.0',
        expected: installed === latest.version ? '1.2.0' : '1.1.0',
        latestReleaseExpects: latest.mobileVersion ?? null,
        differs: installed === latest.version,
        pullCommand: 'docker pull ghcr.io/martian56/redcell-mobile:latest',
        detail: '',
      };
    },
  };
}
