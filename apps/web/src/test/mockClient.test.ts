import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createMockClient, type ApiClient } from '@redcell/api-client';

// The mock client backs the app with no server. Every test gets a fresh
// in-memory dataset so cases never see each other's writes.
let client: ApiClient;
beforeEach(() => {
  client = createMockClient();
});

describe('sessions', () => {
  it('lists the seeded sessions', async () => {
    const sessions = await client.sessions.list();
    expect(sessions.length).toBeGreaterThan(0);
  });

  it('never reports activity older than the runs and messages of a session', async () => {
    for (const session of await client.sessions.list()) {
      const runs = await client.runs.list(session.id);
      const messages = (await Promise.all(runs.map((run) => client.chat.history(run.id)))).flat();
      const times = [session.createdAt, ...runs.map((run) => run.startedAt), ...messages.map((m) => m.ts)];
      const newest = Math.max(...times.map((at) => Date.parse(at)));
      expect(Date.parse(session.lastActiveAt ?? session.createdAt), session.name).toBeGreaterThanOrEqual(newest);
    }
  });

  it('refuses to delete the seeded demo session while its run is live', async () => {
    await expect(client.sessions.remove('ses-acme')).rejects.toMatchObject({
      status: 409,
      detail: 'This session has a run in progress. Stop it before deleting the session.',
    });
    const sessions = await client.sessions.list();
    expect(sessions.some((session) => session.id === 'ses-acme')).toBe(true);
  });

  it('deletes the seeded demo session once its run has stopped', async () => {
    await client.runs.stop('run-acme-1');
    await client.sessions.remove('ses-acme');
    const sessions = await client.sessions.list();
    expect(sessions.some((session) => session.id === 'ses-acme')).toBe(false);
  });

  it('creates a session and makes it retrievable', async () => {
    const created = await client.sessions.create({
      name: 'Acme test',
      client: 'Acme',
      scope: ['*.acme.test'],
      targets: ['https://acme.test'],
    });
    expect(created.id).toBeTruthy();
    expect(created.status).toBe('active');
    const fetched = await client.sessions.get(created.id);
    expect(fetched.name).toBe('Acme test');
  });

  it('refuses a server or proxy that does not exist', async () => {
    const base = { name: 'S', client: 'C', scope: ['*.acme.test'], targets: ['https://acme.test'] };
    const before = (await client.sessions.list()).length;
    const noServer = { status: 422, detail: 'There is no server with id srv-missing.' };
    const noProxy = { status: 422, detail: 'There is no proxy with id px-missing.' };
    await expect(client.sessions.create({ ...base, serverId: 'srv-missing' })).rejects.toMatchObject(noServer);
    await expect(
      client.sessions.create({ ...base, servers: [{ serverId: 'srv-missing', role: 'pivot' }] }),
    ).rejects.toMatchObject(noServer);
    await expect(client.sessions.create({ ...base, servers: [{ serverId: '', role: 'pivot' }] })).rejects.toMatchObject({
      status: 422,
    });
    await expect(client.sessions.create({ ...base, proxyId: 'px-missing' })).rejects.toMatchObject(noProxy);
    expect(await client.sessions.list()).toHaveLength(before);

    const session = await client.sessions.create({ ...base, serverId: '', proxyId: '' });
    expect(session.servers).toEqual([]);
    await expect(client.sessions.update(session.id, { proxyId: 'px-missing' })).rejects.toMatchObject(noProxy);
    await expect(
      client.sessionServers.attach(session.id, { serverId: 'srv-missing', role: 'execution' }),
    ).rejects.toMatchObject(noServer);
    expect(await client.sessionServers.list(session.id)).toEqual([]);
  });

  it('throws for an unknown session id', async () => {
    await expect(client.sessions.get('ses-nope')).rejects.toThrow();
  });

  it('refuses to delete a session while a run is in progress', async () => {
    const session = await client.sessions.create({ name: 'busy', client: 'Acme', scope: ['*.acme.test'], targets: ['https://acme.test'] });
    const run = await client.runs.create(session.id, { name: 'r', model: 'kimi-k3' });
    expect(run.status).toBe('running');
    await expect(client.sessions.remove(session.id)).rejects.toMatchObject({
      status: 409,
      detail: 'This session has a run in progress. Stop it before deleting the session.',
    });
    await expect(client.sessions.get(session.id)).resolves.toMatchObject({ id: session.id });
  });

  it('deletes a session once its run is stopped', async () => {
    const session = await client.sessions.create({ name: 'done', client: 'Acme', scope: ['*.acme.test'], targets: ['https://acme.test'] });
    const run = await client.runs.create(session.id, { name: 'r', model: 'kimi-k3' });
    await client.runs.stop(run.id);
    await client.sessions.remove(session.id);
    await expect(client.sessions.get(session.id)).rejects.toThrow();
  });

  it('takes the run status from the highest id when runs start together', async () => {
    const finished = await client.runs.get('run-initech-1');
    const clock = vi.spyOn(Date.prototype, 'toISOString').mockReturnValue(finished.startedAt);
    const tied = await client.runs.create('ses-initech', {});
    clock.mockRestore();
    await client.runs.stop(tied.id);
    expect(tied.startedAt).toBe(finished.startedAt);
    expect(finished.id > tied.id).toBe(true);
    expect((await client.sessions.get('ses-initech')).runStatus).toBe('completed');
  });

  it('stores exclusions on create, updates them and clears them to empty', async () => {
    const empty = await client.sessions.create({
      name: 'No exclusions',
      client: 'Acme',
      scope: ['*.acme.test'],
      targets: ['https://acme.test'],
    });
    expect(empty.exclusions).toEqual([]);

    const created = await client.sessions.create({
      name: 'With exclusions',
      client: 'Acme',
      scope: ['*.acme.test'],
      targets: ['https://acme.test'],
      exclusions: ['admin.acme.test', '10.0.0.5'],
    });
    expect(created.exclusions).toEqual(['admin.acme.test', '10.0.0.5']);

    const updated = await client.sessions.update(created.id, { exclusions: ['payroll'] });
    expect(updated.exclusions).toEqual(['payroll']);

    const cleared = await client.sessions.update(created.id, { exclusions: [] });
    expect(cleared.exclusions).toEqual([]);
    expect((await client.sessions.get(created.id)).exclusions).toEqual([]);
  });

  it('refuses to delete a session whose run is paused', async () => {
    const created = await client.sessions.create({
      name: 'Paused session',
      client: 'Acme',
      scope: ['*.acme.test'],
      targets: ['https://acme.test'],
    });
    const run = await client.runs.create(created.id, { name: 'r', model: 'kimi-k3' });
    await client.runs.pause(run.id);
    await expect(client.sessions.remove(created.id)).rejects.toMatchObject({ status: 409 });
    expect((await client.sessions.get(created.id)).id).toBe(created.id);
  });

  it('answers 404 when the session to delete does not exist', async () => {
    await expect(client.sessions.remove('ses-nope')).rejects.toMatchObject({ status: 404, detail: 'session not found' });
  });
});

describe('notifications', () => {
  it('treats an empty kind as no filter', async () => {
    const all = (await client.notifications.list()).items;
    expect(all.length).toBeGreaterThan(0);
    expect((await client.notifications.list({ kind: '' })).items).toEqual(all);
    expect((await client.notifications.list({ kind: 'nothing' })).items).toEqual([]);
  });
});

describe('knowledge used by runs', () => {
  it('stays in the session history after a run is paused or stopped', async () => {
    const used = async () =>
      (await client.events.sessionHistory('ses-acme', { type: 'knowledge' })).map((e) => e.runId);
    expect(await used()).toContain('run-acme-1');
    await client.runs.pause('run-acme-1');
    expect(await used()).toContain('run-acme-1');
    await client.runs.stop('run-acme-1');
    expect(await used()).toContain('run-acme-1');
  });
});

describe('evidence', () => {
  it('returns the proxy entries bound to a finding', async () => {
    const findings = await client.findings.list('ses-acme');
    const first = findings[0]!;
    const second = findings[1]!;
    expect(await client.proxy.evidence('ses-acme', first.id)).toEqual([]);

    const bound = await client.proxy.bindEvidence('ses-acme', first.id, ['1042']);
    expect(bound).toMatchObject([{ id: '1042', findingId: first.id, findingTitle: first.title }]);
    expect(await client.proxy.evidence('ses-acme', first.id)).toEqual(bound);
    expect(await client.proxy.evidence('ses-acme', second.id)).toEqual([]);
    expect((await client.proxy.history('ses-acme')).find((entry) => entry.id === '1042')?.findingId).toBe(first.id);
  });

  it('refuses an unknown finding', async () => {
    await expect(client.proxy.bindEvidence('ses-acme', 'f-none', ['1042'])).rejects.toMatchObject({ status: 404 });
  });
});

describe('knowledge list and count', () => {
  it.each([
    [{}, ['ke-1', 'ke-2', 'ke-3', 'ke-4']],
    [{ category: 'technique' }, ['ke-1', 'ke-4']],
    [{ q: 'LOCKOUT' }, ['ke-2']],
    [{ q: 'jwt' }, []],
    [{ q: '', category: '' }, ['ke-1', 'ke-2', 'ke-3', 'ke-4']],
    [{ category: 'technique', q: 'express', origin: 'learned' }, ['ke-1']],
    [{ category: 'technique', q: 'express', origin: 'operator' }, []],
  ])('apply the same filters for %o', async (params, expected) => {
    const memory = createMockClient().memory;
    expect((await memory.knowledge(params)).map((e) => e.id)).toEqual(expected);
    expect(await memory.knowledgeCount(params)).toEqual({ total: expected.length });
  });

  it('counts every match, not just the page', async () => {
    const memory = createMockClient().memory;
    expect(await memory.knowledge({ category: 'technique', limit: 1 })).toHaveLength(1);
    expect(await memory.knowledgeCount({ category: 'technique', limit: 1 })).toEqual({ total: 2 });
  });
});

describe('playbooks', () => {
  const BUILTIN = 'Passive OSINT and subdomain enumeration';
  const doc = (name: string, description = 'Mine.', body = 'My own notes.') =>
    `---\nname: ${name}\ndescription: ${description}\n---\n\n${body}\n`;

  it.each([
    ['text without a frontmatter block', 'My own notes.', '422 playbook must start with a frontmatter block'],
    ['another name in the frontmatter', doc('Other notes'), '422 name in the frontmatter does not match'],
    ['a missing description', doc('Lab notes', ''), '422 frontmatter is missing a description'],
    ['an empty body', doc('Lab notes', 'Mine.', ''), '422 playbook body after the frontmatter is empty'],
  ])('refuses %s', async (_case, body, message) => {
    await expect(client.skills.save('Lab notes', body)).rejects.toThrow(message);
    await expect(client.skills.get('Lab notes')).rejects.toThrow('404');
  });

  it('puts the text of a built-in playbook back when its override is removed', async () => {
    const before = await client.skills.get(BUILTIN);
    const body = doc(BUILTIN);
    expect(await client.skills.save(BUILTIN, body)).toMatchObject({ overridesBuiltin: true, customized: true, body });
    await client.skills.remove(BUILTIN);
    expect(await client.skills.get(BUILTIN)).toEqual(before);
  });

  it('leaves a built-in playbook as it was after switching it off and on', async () => {
    expect(await client.skills.setEnabled(BUILTIN, false)).toMatchObject({ enabled: false });
    expect(await client.skills.setEnabled(BUILTIN, true)).toMatchObject({ enabled: true, customized: false });
  });
});

describe('plugins', () => {
  it.each([
    ['acme/lab', 'acme/lab'],
    ['https://github.com/acme/lab', 'acme/lab'],
    ['https://www.github.com/acme/lab', 'acme/lab'],
    ['github.com/acme/lab', 'acme/lab'],
    ['www.github.com/acme/lab', 'acme/lab'],
    ['github.com/acme/lab/tree/v1', 'acme/lab@v1'],
    ['https://github.com/acme/lab.git/', 'acme/lab'],
    ['github.com/acme/lab.git', 'acme/lab'],
    ['www.github.com/acme/lab/', 'acme/lab'],
    ['https://github.com/acme/lab/tree/feature/x', 'acme/lab@feature/x'],
  ])('previews %s', async (source, expected) => {
    expect((await client.plugins.preview({ source })).source).toBe(expected);
  });

  it('refuses an install when every chosen playbook collides', async () => {
    await client.skills.save('GraphQL testing', '---\nname: GraphQL testing\ndescription: Mine.\n---\n\nMy own notes.\n');
    const input = { source: 'acme/lab' };
    const preview = await client.plugins.preview(input);
    await expect(client.plugins.install(input, preview.commit, ['graphql-testing'])).rejects.toThrow('422');
    expect(await client.plugins.list()).toEqual([]);
  });

  it('keeps a custom playbook that has the name of an imported one', async () => {
    const body = '---\nname: GraphQL testing\ndescription: Mine.\n---\n\nMy own notes.\n';
    await client.skills.save('GraphQL testing', body);
    const input = { source: 'acme/lab' };
    const preview = await client.plugins.preview(input);
    expect(preview.skills.find((k) => k.name === 'graphql-testing')).toMatchObject({ collides: true });
    const result = await client.plugins.install(input, preview.commit, ['graphql-testing', 'jwt-testing']);
    expect(result.installed).toEqual(['jwt-testing']);
    expect(result.skipped).toEqual([{ name: 'graphql-testing', reason: 'a custom playbook already has this name' }]);
    await client.plugins.remove(result.plugin.id);
    expect((await client.skills.get('GraphQL testing')).body).toBe(body);
  });

  it('lists the plugins of a marketplace and installs the chosen one', async () => {
    const source = 'acme/marketplace';
    const listed = await client.plugins.preview({ source });
    expect(listed.skills).toEqual([]);
    expect(listed.entries.map((e) => e.name)).toContain('web-kit');
    const input = { source, plugin: 'web-kit' };
    const preview = await client.plugins.preview(input);
    expect(preview.entry).toBe('web-kit');
    const { plugin } = await client.plugins.install(input, preview.commit, preview.skills.map((k) => k.name));
    expect(plugin).toMatchObject({ name: 'web-kit', source, entry: 'web-kit', skillCount: 2 });
    await client.plugins.remove(plugin.id);
    await expect(client.plugins.preview({ source, plugin: 'cloud-kit' })).rejects.toThrow('422');
  });

  it('gives a plugin a new id after another one is removed', async () => {
    const install = async (input: { source: string; plugin?: string }) => {
      const preview = await client.plugins.preview(input);
      const names = preview.skills.filter((k) => !k.reason).map((k) => k.name);
      return (await client.plugins.install(input, preview.commit, names)).plugin;
    };
    const web = await install({ source: 'acme/marketplace', plugin: 'web-kit' });
    const skills = await install({ source: 'martian56/redcell-skills' });
    await client.plugins.remove(web.id);
    const network = await install({ source: 'acme/marketplace', plugin: 'network-kit' });

    expect(new Set([web.id, skills.id, network.id]).size).toBe(3);
    expect((await client.plugins.list()).map((p) => p.name)).toEqual(['redcell-skills', 'network-kit']);
    expect((await client.plugins.get(skills.id)).skills.map((k) => k.name)).toEqual(['graphql-testing', 'jwt-testing']);
  });

  it.each([
    'github.com/acme/..',
    'acme/.git',
    'github.com/-acme/lab',
    'github.com/acme/lab/tree/v1..v2',
    'github.com/acme/lab/tree/a//b',
    'acme/lab@-x',
    'acme/lab@v1/',
  ])('refuses %s like the server does', async (source) => {
    await expect(client.plugins.preview({ source })).rejects.toThrow('422');
  });

  it('refuses an address outside GitHub', async () => {
    await expect(client.plugins.preview({ source: 'https://evil.test/acme/lab' })).rejects.toThrow('422');
    await expect(client.plugins.preview({ source: 'http://github.com/acme/lab' })).rejects.toThrow('422');
    await expect(client.plugins.preview({ source: 'http://www.github.com/acme/lab' })).rejects.toThrow('422');
  });
});

describe('runs', () => {
  it('allows one live run per session and makes the new run the active one', async () => {
    const first = await client.runs.create('ses-initech', { name: 'first' });
    await expect(client.runs.create('ses-initech', { name: 'second' })).rejects.toMatchObject({
      status: 409,
      detail: 'this session already has a run in progress; stop it or wait for it to finish',
    });
    await client.runs.stop(first.id);
    const second = await client.runs.create('ses-initech', { name: 'second' });
    expect((await client.sessions.get('ses-initech')).activeRunId).toBe(second.id);
  });

  it('moves a run through pause, resume, and stop', async () => {
    const run = await client.runs.create('ses-initech', { name: 'r', model: 'kimi-k3' });
    expect(run.status).toBe('running');
    expect((await client.runs.pause(run.id)).status).toBe('paused');
    expect((await client.runs.resume(run.id)).status).toBe('running');
    expect((await client.runs.stop(run.id)).status).toBe('stopped');
  });

  it('names a run without a name the way the server does', async () => {
    const session = await client.sessions.create({
      name: 'Acme test',
      client: 'Acme',
      scope: ['*.acme.test'],
      targets: ['https://acme.test'],
      brief: 'Retest the fixes',
    });
    const name = async (input: { name?: string; instruction?: string }) => {
      const run = await client.runs.create(session.id, { model: 'kimi-k3', ...input });
      await client.runs.stop(run.id);
      return run.name;
    };
    expect(await name({})).toBe('Retest the fixes');
    expect(await name({})).toMatch(/^Run 2, /);
    expect(await name({ instruction: '...' })).toMatch(/^Run 3, /);
    expect(await name({ instruction: 'a'.repeat(100) })).toBe(`${'a'.repeat(48)}...`);
    expect(await name({ instruction: 'Review the login and password reset code' })).toBe(
      'Review the login and password reset...',
    );
    expect(await name({ instruction: `${'a'.repeat(47)}\u{1F600}` })).toBe(`${'a'.repeat(47)}\u{1F600}`);
    expect(await name({ name: '  Nightly retest ' })).toBe('  Nightly retest ');
  });

  it('lists recent runs across sessions with live runs first, then newest activity', async () => {
    const recent = await client.runs.recent();
    expect(recent.map((r) => r.id)).toEqual(['run-globex-1', 'run-acme-1', 'run-initech-1']);
    expect(recent[0]!.sessionName).toBe('Globex Internal Netpen');
    expect(recent[2]!.sessionName).toBe('Initech Bug Bounty');

    await client.runs.stop('run-globex-1');
    expect((await client.runs.recent()).map((r) => r.id)).toEqual(['run-acme-1', 'run-globex-1', 'run-initech-1']);
  });

  it('limits recent runs', async () => {
    for (let i = 0; i < 10; i++) {
      const run = await client.runs.create('ses-initech', { name: `r${i}`, model: 'kimi-k3' });
      await client.runs.stop(run.id);
    }
    expect(await client.runs.recent(8)).toHaveLength(8);
    expect(await client.runs.recent(2)).toHaveLength(2);
  });
});

describe('findings', () => {
  async function findWithFindings() {
    const sessions = await client.sessions.list();
    for (const s of sessions) {
      const findings = await client.findings.list(s.id);
      if (findings.length) return { sessionId: s.id, findings };
    }
    throw new Error('expected a fixture session with findings');
  }

  it('marks a finding verified', async () => {
    const { findings } = await findWithFindings();
    const verified = await client.findings.verify(findings[0]!.id);
    expect(verified.status).toBe('verified');
  });

  it('sets an arbitrary triage status', async () => {
    const { findings } = await findWithFindings();
    const dismissed = await client.findings.setStatus(findings[0]!.id, 'dismissed');
    expect(dismissed.status).toBe('dismissed');
  });

  it('merges duplicates by dismissing them and keeping the primary', async () => {
    const { sessionId, findings } = await findWithFindings();
    if (findings.length < 2) return; // fixtures always have several, but stay safe
    const [primary, dup] = findings;
    const kept = await client.findings.merge(primary!.id, [dup!.id]);
    expect(kept.id).toBe(primary!.id);
    const after = await client.findings.list(sessionId);
    expect(after.find((f) => f.id === dup!.id)!.status).toBe('dismissed');
    expect(after.find((f) => f.id === primary!.id)!.status).not.toBe('dismissed');
  });
});

describe('coverage', () => {
  it('computes the stats from the hosts of the session', async () => {
    const hosts = await client.coverage.hosts('ses-acme');
    expect(hosts.some((host) => host.tested)).toBe(true);
    expect(hosts.some((host) => !host.tested)).toBe(true);
    const tested = hosts.filter((host) => host.tested).length;
    expect(await client.coverage.stats('ses-acme')).toEqual({
      totalHosts: hosts.length,
      testedHosts: tested,
      coveragePct: (tested / hosts.length) * 100,
      totalHits: hosts.reduce((sum, host) => sum + host.hits, 0),
    });
  });

  it('returns zeros for a session without hosts', async () => {
    expect(await client.coverage.hosts('ses-none')).toEqual([]);
    expect(await client.coverage.stats('ses-none')).toEqual({ totalHosts: 0, testedHosts: 0, coveragePct: 0, totalHits: 0 });
  });
});

describe('servers.test', () => {
  it('reports a reachable private host as connected', async () => {
    const server = await client.servers.create({ name: 'lab', host: '10.0.0.5', username: 'root' });
    const result = await client.servers.test(server.id);
    expect(result.ok).toBe(true);
    expect(result.status).toBe('connected');
  });

  it('reports an arbitrary public host as an error', async () => {
    const server = await client.servers.create({ name: 'wan', host: 'scanme.example.com', username: 'root' });
    const result = await client.servers.test(server.id);
    expect(result.ok).toBe(false);
    expect(result.status).toBe('error');
  });
});

describe('proxies.test', () => {
  it('marks a normal proxy healthy', async () => {
    const proxy = await client.proxies.create({ label: 'p', url: 'http://1.2.3.4:8080', kind: 'http', auth: 'open' });
    const result = await client.proxies.test(proxy.id);
    expect(result.ok).toBe(true);
    expect(result.status).toBe('healthy');
  });

  it('marks a proxy on the 10.8.x tunnel dead', async () => {
    const proxy = await client.proxies.create({ label: 'vpn', url: 'socks5://10.8.0.1:1080', kind: 'socks5', auth: 'open' });
    const result = await client.proxies.test(proxy.id);
    expect(result.ok).toBe(false);
    expect(result.status).toBe('dead');
  });
});

describe('settings', () => {
  it('round-trips a saved settings object', async () => {
    const current = await client.settings.get();
    const next = { ...current, report: { ...current.report, companyName: 'Test Co' } };
    const saved = await client.settings.save(next);
    expect(saved.report.companyName).toBe('Test Co');
    expect((await client.settings.get()).report.companyName).toBe('Test Co');
  });

  it('lists keyless providers in the available models regardless of stored keys', async () => {
    const models = await client.settings.availableModels();
    // Ollama needs no key, so at least one of its models is always available.
    expect(models.some((m) => m.provider === 'ollama')).toBe(true);
  });
});

describe('browser', () => {
  it('control echoes the owner and vncUrl points at the browser ws', async () => {
    const res = await client.browser.control('ses-1', 'operator');
    expect(res.owner).toBe('operator');
    expect(client.browser.vncUrl('ses-1')).toContain('/ws/browser/');
  });

  it('publishes owner changes and releases control on logout', async () => {
    const seen: Array<{ owner: 'operator' | 'agent'; claim?: string | null; rev?: number }> = [];
    const unsub = client.browser.subscribe('ses-1', (state) => seen.push(state));
    await new Promise((r) => setTimeout(r, 20));
    expect(seen).toEqual([{ owner: 'agent', claim: null, rev: 0 }]);

    expect(await client.browser.control('ses-1', 'operator', { claim: 'a' })).toEqual({
      owner: 'operator',
      claim: 'a',
      rev: 1,
    });
    expect(await client.browser.control('ses-1', 'operator', { claim: 'b' })).toEqual({
      owner: 'operator',
      claim: 'b',
      rev: 2,
    });
    await client.auth.logout();
    unsub();

    expect(seen).toEqual([
      { owner: 'agent', claim: null, rev: 0 },
      { owner: 'operator', claim: 'a', rev: 1 },
      { owner: 'operator', claim: 'b', rev: 2 },
      { owner: 'agent', claim: null, rev: 3 },
    ]);
    expect((await client.browser.start('ses-1')).owner).toBe('agent');
    expect(await client.browser.control('ses-1', 'operator', { claim: 'a' })).toEqual({
      owner: 'agent',
      claim: null,
      rev: 3,
    });
    expect(await client.browser.control('ses-1', 'operator', { claim: 'b' })).toEqual({
      owner: 'agent',
      claim: null,
      rev: 3,
    });

    await client.auth.login('admin', 'admin');
    expect(await client.browser.control('ses-1', 'operator', { claim: 'a' })).toEqual({
      owner: 'agent',
      claim: null,
      rev: 3,
    });
    expect(await client.browser.control('ses-1', 'operator', { claim: 'c' })).toEqual({
      owner: 'operator',
      claim: 'c',
      rev: 4,
    });
  });
});

describe('session servers', () => {
  it('clears the execution server only when that server is detached', async () => {
    const a = await client.servers.create({ name: 'a', host: '10.0.0.8', username: 'root', authMethod: 'key' });
    const b = await client.servers.create({ name: 'b', host: '10.0.0.9', username: 'root', authMethod: 'key' });
    const s = await client.sessions.create({ name: 'S', client: 'C', scope: [], targets: ['10.10.10.3'] });
    await client.sessionServers.attach(s.id, { serverId: a.id, role: 'execution' });

    await client.sessionServers.detach(s.id, b.id, 'execution');
    expect((await client.sessions.get(s.id)).serverId).toBe(a.id);
    expect(await client.sessionServers.list(s.id)).toEqual([{ serverId: a.id, role: 'execution' }]);

    await client.sessionServers.detach(s.id, a.id, 'execution');
    expect((await client.sessions.get(s.id)).serverId).toBeUndefined();
    expect(await client.sessionServers.list(s.id)).toEqual([]);
  });
});

describe('servers and proxies in use', () => {
  const base = { name: 'S', client: 'C', scope: [], targets: ['10.10.10.3'] };

  it('refuses to delete a server a session uses in any role and counts each session once', async () => {
    const { id } = await client.servers.create({ name: 'box', host: '10.0.0.9', username: 'root', authMethod: 'key' });
    const s = await client.sessions.create({ ...base, serverId: id });
    await client.sessionServers.attach(s.id, { serverId: id, role: 'pivot' });
    await expect(client.servers.remove(id)).rejects.toMatchObject({
      status: 409,
      detail: '1 session uses this server. Pick another server for them first.',
    });
    await client.sessions.update(s.id, { serverId: null });
    const other = await client.sessions.create({ ...base, serverId: id });
    await expect(client.servers.remove(id)).rejects.toMatchObject({
      detail: '2 sessions use this server. Pick another server for them first.',
    });
    await client.sessions.remove(s.id);
    await client.sessions.remove(other.id);
    await client.servers.remove(id);
    await expect(client.servers.get(id)).rejects.toThrow();
  });

  it('refuses to delete a proxy a session uses', async () => {
    const { id } = await client.proxies.create({ label: 'p', url: 'http://p:8080', kind: 'http', auth: 'open' });
    const s = await client.sessions.create({ ...base, proxyId: id });
    await expect(client.proxies.remove(id)).rejects.toMatchObject({
      status: 409,
      detail: '1 session uses this proxy. Pick another proxy for them first.',
    });
    await client.sessions.update(s.id, { proxyId: null });
    await client.proxies.remove(id);
    await expect(client.proxies.get(id)).rejects.toThrow();
  });
});

describe('vpn profiles', () => {
  it('keeps a session to a proxy or a VPN, never both', async () => {
    const base = { name: 'S', client: 'C', scope: [], targets: ['10.10.10.3'] };
    await expect(client.sessions.create({ ...base, proxyId: 'px-1', vpnProfileId: 'vpn-1' })).rejects.toMatchObject({
      status: 422,
    });
    const s = await client.sessions.create({ ...base, vpnProfileId: 'vpn-1' });
    await expect(client.sessions.update(s.id, { proxyId: 'px-1' })).rejects.toMatchObject({ status: 422 });
    const swapped = await client.sessions.update(s.id, { proxyId: 'px-1', vpnProfileId: null });
    expect(swapped.proxyId).toBe('px-1');
    expect(swapped.vpnProfileId).toBeUndefined();
  });

  it('refuses to delete a profile in use and counts its sessions', async () => {
    await client.sessions.create({ name: 'S', client: 'C', scope: [], targets: [], vpnProfileId: 'vpn-2' });
    expect((await client.vpn.get('vpn-2')).sessions).toBe(1);
    await expect(client.vpn.remove('vpn-2')).rejects.toMatchObject({ status: 409 });
  });

  it('creates, tests and removes a profile', async () => {
    const p = await client.vpn.create({ name: 'lab', config: 'client\nremote 10.0.0.1 1194\n<ca>\nx\n</ca>\n' });
    expect(p.kind).toBe('openvpn');
    expect(p.summary.hasInlineCerts).toBe(true);
    const r = await client.vpn.test(p.id);
    expect(r.ok).toBe(true);
    expect((await client.vpn.get(p.id)).status).toBe('connected');
    await client.vpn.remove(p.id);
    await expect(client.vpn.get(p.id)).rejects.toThrow();
  });
});

describe('planning sessions', () => {
  it('starts a draft from the first message and answers with a settings card', async () => {
    const session = await client.sessions.createDraft({ text: 'Pentest https://shop.acme.io' });
    expect(session.status).toBe('planning');
    const runId = session.activeRunId!;
    expect((await client.runs.get(runId)).kind).toBe('planning');
    const cards: string[] = [];
    const unsub = client.chat.subscribe(runId, (m) => m.card && cards.push(m.card.type));
    await new Promise((r) => setTimeout(r, 1200));
    unsub();
    expect(cards).toEqual(['settings']);
    const drafted = await client.sessions.get(session.id);
    expect(drafted.targets).toEqual(['https://shop.acme.io']);
    expect((await client.runs.recent(50)).some((r) => r.id === runId)).toBe(false);
  });

  it('refuses to start without targets and blocks a new run while planning', async () => {
    const session = await client.sessions.createDraft({});
    await expect(client.sessions.start(session.id)).rejects.toMatchObject({ status: 422 });
    await expect(client.runs.create(session.id, { name: 'r', model: 'm' })).rejects.toMatchObject({ status: 409 });
    await expect(client.sessions.update(session.id, { status: 'active' })).rejects.toMatchObject({ status: 422 });
  });

  it('starts once, from the start route or a confirmed start card', async () => {
    const first = await client.sessions.start('ses-lame');
    expect(first.session.status).toBe('active');
    expect(first.run.kind).toBe('engagement');
    expect((await client.runs.get('run-lame-plan')).status).toBe('completed');
    await expect(client.sessions.start('ses-lame')).rejects.toMatchObject({ status: 409 });

    const other = await client.sessions.createDraft({});
    await client.sessions.update(other.id, { kind: 'network', scope: ['acme.io'], targets: ['https://acme.io'] });
    await client.chat.send(other.activeRunId!, 'yes');
    expect((await client.sessions.get(other.id)).status).toBe('planning');
    await client.chat.send(other.activeRunId!, 'start it');
    await new Promise((r) => setTimeout(r, 2200));
    await client.chat.send(other.activeRunId!, 'yes');
    expect((await client.sessions.get(other.id)).status).toBe('active');
  });

  it('keeps proxy and VPN exclusive when settings change', async () => {
    const session = await client.sessions.createDraft({});
    await client.sessions.update(session.id, { proxyId: 'px-1' });
    await expect(client.sessions.update(session.id, { vpnProfileId: 'vpn-1' })).rejects.toMatchObject({ status: 422 });
    const after = await client.sessions.update(session.id, { vpnProfileId: 'vpn-1', proxyId: null, serverId: 'srv-1' });
    expect(after.proxyId).toBeUndefined();
    expect(after.servers).toEqual([{ serverId: 'srv-1', role: 'execution' }]);
  });
});

describe('planning retry', () => {
  it('answers the last operator message again and refuses once the run started', async () => {
    const replies: string[] = [];
    const unsub = client.chat.subscribe('run-lame-plan', (m) => m.role === 'assistant' && !m.options && replies.push(m.id));
    await client.runs.retryPlanning('run-lame-plan');
    await new Promise((r) => setTimeout(r, 1200));
    unsub();
    expect(replies.length).toBeGreaterThan(0);
    await client.sessions.start('ses-lame');
    await expect(client.runs.retryPlanning('run-lame-plan')).rejects.toMatchObject({ status: 409 });
  });
});

describe('messages sent while the chat is busy', () => {
  it('does not start a second reply when asked to try again during one', async () => {
    const session = await client.sessions.createDraft({ text: 'hello' });
    await client.runs.retryPlanning(session.activeRunId!);
    await new Promise((r) => setTimeout(r, 2200));
    expect((await client.chat.history(session.activeRunId!)).filter((m) => m.role === 'assistant')).toHaveLength(1);
  });

  it('queues them and answers one after another', async () => {
    const session = await client.sessions.createDraft({ text: 'hello' });
    const runId = session.activeRunId!;
    const two = await client.chat.send(runId, 'two');
    const three = await client.chat.send(runId, 'three');
    const four = await client.chat.send(runId, 'four');
    expect([two.queued, three.queued, four.queued]).toEqual([true, true, true]);
    expect((await client.chat.queue(runId)).map((m) => m.text)).toEqual(['two', 'three', 'four']);
    await client.chat.unqueue(runId, three.id);
    await expect(client.chat.unqueue(runId, three.id)).rejects.toMatchObject({ status: 409 });
    await new Promise((r) => setTimeout(r, 3000));
    const thread = await client.chat.history(runId);
    expect(thread.map((m) => (m.role === 'operator' ? m.text : 'reply'))).toEqual([
      'hello', 'reply', 'two', 'reply', 'four', 'reply',
    ]);
    expect(thread.some((m) => m.queued)).toBe(false);
    expect(await client.chat.queue(runId)).toEqual([]);
  });

  it('hands what is still queued to the run when planning ends', async () => {
    const session = await client.sessions.createDraft({ text: 'Pentest https://shop.acme.io' });
    await client.sessions.update(session.id, { kind: 'network', scope: ['acme.io'], targets: ['https://acme.io'] });
    await client.chat.send(session.activeRunId!, 'skip the blog');
    const { run } = await client.sessions.start(session.id);
    expect(await client.chat.queue(session.activeRunId!)).toEqual([]);
    expect((await client.chat.history(run.id)).map((m) => m.text)).toEqual(['skip the blog']);
  });

  it('answers the messages handed to a run one after another, so stop leaves no reply behind', async () => {
    const session = await client.sessions.createDraft({ text: 'Pentest https://shop.acme.io' });
    await client.sessions.update(session.id, { kind: 'network', scope: ['acme.io'], targets: ['https://acme.io'] });
    await client.chat.send(session.activeRunId!, 'two');
    await client.chat.send(session.activeRunId!, 'three');
    const { run } = await client.sessions.start(session.id);
    await client.runs.stop(run.id);
    await client.chat.stopReply(run.id);
    await client.chat.stopReply(run.id);
    await new Promise((r) => setTimeout(r, 2500));
    expect((await client.chat.history(run.id)).map((m) => (m.role === 'operator' || m.card ? m.text : 'reply'))).toEqual([
      'two', 'three', 'Stopped.', 'Stopped.',
    ]);
  });

  it('keeps the queue in order after the run resumes, except for priority messages', async () => {
    const runId = 'run-acme-1';
    await client.runs.stop(runId);
    await client.chat.send(runId, 'one');
    expect((await client.chat.send(runId, 'two')).queued).toBe(true);
    await client.runs.resume(runId);
    const three = await client.chat.send(runId, 'three');
    const urgent = await client.chat.send(runId, 'urgent', { priority: true });
    expect([three.queued, urgent.queued]).toEqual([true, undefined]);
    expect((await client.chat.queue(runId)).map((m) => m.text)).toEqual(['two', 'three']);
  });

  it('queues behind a reply that is still being given after the run resumed', async () => {
    const runId = 'run-acme-1';
    await client.runs.stop(runId);
    const one = await client.chat.send(runId, 'one');
    await client.runs.resume(runId);
    const two = await client.chat.send(runId, 'two');
    expect(two.queued).toBe(true);
    expect((await client.chat.queue(runId)).map((m) => m.text)).toEqual(['two']);
    await client.chat.sendQueued(runId, two.id);
    await new Promise((r) => setTimeout(r, 2200));
    const thread = (await client.chat.history(runId)).map((m) => m.text);
    expect(thread.slice(thread.indexOf('one'), thread.indexOf('two'))).toContain('Stopped.');
    expect(thread.some((text) => text.includes('toward: one.'))).toBe(false);
  });

  it('does not queue messages to a live run behind its own reply', async () => {
    expect((await client.chat.send('run-acme-1', 'one')).queued).toBeUndefined();
    expect((await client.chat.send('run-acme-1', 'two')).queued).toBeUndefined();
  });

  it('names and stops the message being answered, not the newest one', async () => {
    const session = await client.sessions.createDraft({ text: 'Pentest https://shop.acme.io' });
    await client.sessions.update(session.id, { kind: 'network', scope: ['acme.io'], targets: ['https://acme.io'] });
    const two = await client.chat.send(session.activeRunId!, 'two');
    const three = await client.chat.send(session.activeRunId!, 'three');
    const { run } = await client.sessions.start(session.id);
    await client.runs.stop(run.id);
    expect((await client.chat.replyInProgress(run.id)).messageId).toBe(two.id);
    await expect(client.chat.stopReply(run.id, three.id)).rejects.toMatchObject({ status: 409 });
    await client.chat.stopReply(run.id, two.id);
    expect((await client.chat.replyInProgress(run.id)).messageId).toBe(three.id);
  });

  it('lets a queued message answer the question the run asked meanwhile', async () => {
    vi.useFakeTimers();
    const settle = async <T,>(work: Promise<T>) => {
      await vi.advanceTimersByTimeAsync(150);
      return work;
    };
    const runId = 'run-acme-1';
    const unsub = client.chat.subscribe(runId, () => undefined);
    try {
      await vi.advanceTimersByTimeAsync(5300);
      await settle(client.runs.stop(runId));
      await settle(client.chat.send(runId, 'one'));
      expect((await settle(client.chat.send(runId, 'two'))).queued).toBe(true);
      await settle(client.runs.resume(runId));
      await vi.advanceTimersByTimeAsync(200);
      expect((await settle(client.runs.get(runId))).waitingForOperator).toBeTruthy();
      await vi.advanceTimersByTimeAsync(800);
      expect((await settle(client.runs.get(runId))).waitingForOperator).toBeNull();
    } finally {
      unsub();
      vi.useRealTimers();
    }
  });

  it('answers a message sent now before the ones handed to the run', async () => {
    const session = await client.sessions.createDraft({ text: 'Pentest https://shop.acme.io' });
    await client.sessions.update(session.id, { kind: 'network', scope: ['acme.io'], targets: ['https://acme.io'] });
    await client.chat.send(session.activeRunId!, 'two');
    await client.chat.send(session.activeRunId!, 'three');
    const { run } = await client.sessions.start(session.id);
    await client.runs.stop(run.id);
    const four = await client.chat.send(run.id, 'four');
    expect(four.queued).toBe(true);
    await client.chat.sendQueued(run.id, four.id);
    const said = async () =>
      (await client.chat.history(run.id)).map((m) =>
        m.role === 'operator' || m.card ? m.text : `reply to ${/toward: (\w+)\./.exec(m.text)?.[1]}`,
      );
    expect(await said()).toEqual(['two', 'three', 'Stopped.', 'four']);
    await new Promise((r) => setTimeout(r, 2500));
    expect(await said()).toEqual(['two', 'three', 'Stopped.', 'four', 'reply to four', 'reply to three']);
  });
});

describe('chat media', () => {
  it('seeds a demo with an operator image, a voice message and an agent screenshot', async () => {
    const chat = await client.chat.history('run-acme-1');
    const withMedia = chat.filter((m) => m.attachments?.length);
    expect(withMedia.some((m) => m.role === 'operator' && m.attachments![0]!.kind === 'image')).toBe(true);
    const voice = withMedia.find((m) => m.attachments![0]!.voice);
    expect(voice?.attachments![0]!.transcript).toBe(voice?.text);
    const agent = withMedia.find((m) => m.role === 'assistant');
    expect(agent?.attachments?.[0]?.kind).toBe('image');
    expect(client.files.thumbUrl(agent!.attachments![0]!.fileId)).toMatch(/^data:image\/png;base64,/);
    expect(client.files.viewUrl(voice!.attachments![0]!.fileId)).toMatch(/^data:audio\/wav;base64,/);
  });

  it('attaches a file as an image or a voice recording', async () => {
    const image = await client.files.attach('ses-acme', new Blob(['x'], { type: 'image/png' }), 'a.png');
    expect(image).toMatchObject({ filename: 'a.png', kind: 'image', inline: true });
    const rec = await client.files.attach('ses-acme', new Blob(['x'], { type: 'audio/webm' }), 'v.webm', { voice: true });
    expect(rec).toMatchObject({ kind: 'audio', voice: true });
  });

  it('reports helper models and follows the keys', async () => {
    const before = await client.settings.helpers();
    expect(before.find((x) => x.task === 'hear_audio')?.available).toBe(true);
    await client.settings.removeProviderKey('openai');
    const after = await client.settings.helpers();
    const hear = after.find((x) => x.task === 'hear_audio')!;
    expect(hear.available).toBe(false);
    expect(hear.reason).toMatch(/transcribe audio/);
    await expect(client.chat.transcribe('run-acme-1', 'f')).rejects.toMatchObject({ status: 409 });
  });

  it('transcribes and reads aloud when the helpers exist', async () => {
    const said = await client.chat.transcribe('run-acme-1', 'f');
    expect(said.text.length).toBeGreaterThan(0);
    expect(said.model).toContain('/');
    const audio = await client.chat.speech('c4');
    expect(audio.type).toBe('audio/wav');
  });

  it('keeps helper choices in settings', async () => {
    const s = await client.settings.get();
    await client.settings.save({ ...s, llm: { ...s.llm, helpers: { see_image: { provider: 'openai', model: 'gpt-5.6' } } } });
    const img = (await client.settings.helpers()).find((x) => x.task === 'see_image')!;
    expect(img.configured).toEqual({ provider: 'openai', model: 'gpt-5.6' });
    expect(img.reason).toContain('Chosen in Settings');
  });
});

describe('live chat questions', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('sends one question to every subscriber of a run instead of one per subscriber', async () => {
    vi.useFakeTimers();
    const a: string[] = [];
    const b: string[] = [];
    const offA = client.chat.subscribe('run-globex-1', (m) => a.push(m.id));
    const offB = client.chat.subscribe('run-globex-1', (m) => b.push(m.id));
    vi.advanceTimersByTime(6000);
    expect(a).toHaveLength(1);
    expect(b).toEqual(a);
    offA();
    vi.advanceTimersByTime(30000);
    expect(b).toHaveLength(2);
    expect(a).toHaveLength(1);
    offB();
    vi.advanceTimersByTime(60000);
    expect(b).toHaveLength(2);
    vi.useRealTimers();
    const history = await client.chat.history('run-globex-1');
    expect(history.filter((m) => b.includes(m.id))).toHaveLength(2);
  });
});

describe('agents', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('gives the demo run a realistic mix that changes over time', async () => {
    vi.useFakeTimers();
    const mock = createMockClient();
    const load = async () => {
      const pending = mock.agents.graph('run-acme-1');
      await vi.advanceTimersByTimeAsync(200);
      return (await pending).nodes;
    };
    const count = (nodes: Awaited<ReturnType<typeof load>>, status: string) =>
      nodes.filter((n) => n.role !== 'root' && n.status === status).length;

    const first = await load();
    expect(first).toHaveLength(33);
    expect(['running', 'waiting', 'failed', 'done'].map((s) => count(first, s))).toEqual([3, 1, 1, 27]);

    await vi.advanceTimersByTimeAsync(8_000);
    const later = await load();
    const action = (nodes: typeof first) => nodes.find((n) => n.id === 'ag-web')?.action;
    expect(action(later)).not.toBe(action(first));

    await vi.advanceTimersByTimeAsync(600_000);
    const end = await load();
    expect(end).toHaveLength(39);
    expect(count(end, 'running')).toBe(3);
  });

  it('returns no agents for another run', async () => {
    expect((await client.agents.graph('run-globex-1')).nodes).toEqual([]);
  });
});

describe('the usage of a demo run', () => {
  const RUN = 'run-acme-1';
  const HOUR = 3_600_000;
  afterEach(() => {
    vi.useRealTimers();
  });

  async function settle<T>(work: Promise<T>): Promise<T> {
    await vi.advanceTimersByTimeAsync(500);
    return work;
  }

  const read = async (c: ApiClient) => {
    const { nodes } = await settle(c.agents.graph(RUN));
    const run = await settle(c.runs.get(RUN));
    return { nodes, tokens: run.tokens, costUsd: run.costUsd, past: await settle(c.runs.compactions(RUN)) };
  };

  it.each(['stop', 'pause'] as const)('stands still after %s and goes on from there', async (action) => {
    vi.useFakeTimers();
    const c = createMockClient();
    await vi.advanceTimersByTimeAsync(60_000);
    await settle(c.runs[action](RUN));
    const before = await read(c);
    await vi.advanceTimersByTimeAsync(5 * HOUR);
    expect(await read(c)).toEqual(before);
    await settle(c.runs.resume(RUN));
    const after = await read(c);
    expect(after.past).toEqual(before.past);
    expect(after.tokens - before.tokens).toBeLessThan(200_000);
    await vi.advanceTimersByTimeAsync(5 * HOUR);
    expect((await read(c)).tokens).toBeGreaterThan(after.tokens);
  });
});

describe('the steps of a demo run after a pause', () => {
  const RUN = 'run-acme-1';
  const HOUR = 3_600_000;
  afterEach(() => {
    vi.useRealTimers();
  });

  it('carry the time at which they happened', async () => {
    vi.useFakeTimers();
    const settle = async <T>(work: Promise<T>): Promise<T> => {
      await vi.advanceTimersByTimeAsync(500);
      return work;
    };
    const c = createMockClient();
    const steps = async () => new Map((await settle(c.runs.decisions(RUN, { agentId: 'ag-orch' }))).map((d) => [d.id, d.ts]));
    await vi.advanceTimersByTimeAsync(60_000);
    await settle(c.runs.pause(RUN));
    const paused = Date.now();
    const before = await steps();
    await vi.advanceTimersByTimeAsync(HOUR);
    await settle(c.runs.resume(RUN));
    const resumed = Date.now();
    await vi.advanceTimersByTimeAsync(60_000);
    const after = await steps();
    const fresh = [...after].filter(([id]) => !before.has(id));
    expect(fresh.length).toBeGreaterThan(5);
    fresh.forEach(([, ts]) => expect(Date.parse(ts)).toBeGreaterThan(resumed - 1_000));
    [...after].filter(([id]) => before.has(id)).forEach(([id, ts]) => expect(ts).toBe(before.get(id)));

    await settle(c.runs.pause(RUN));
    await vi.advanceTimersByTimeAsync(HOUR);
    await settle(c.runs.resume(RUN));
    const later = await steps();
    fresh.filter(([id]) => later.has(id)).forEach(([id, ts]) => expect(later.get(id)).toBe(ts));

    await vi.advanceTimersByTimeAsync(2 * HOUR);
    const { nodes } = await settle(c.agents.graph(RUN));
    const times = nodes.flatMap((n) => [n.startedAt, n.finishedAt]).filter((t) => t != null).map((t) => Date.parse(t));
    expect(times.filter((t) => t > paused && t < resumed - 1_000)).toEqual([]);
    expect(times.some((t) => t >= resumed)).toBe(true);
  });
});

describe('the steps of a demo agent that finishes', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('keep the time they had while it worked', async () => {
    vi.useFakeTimers();
    const settle = async <T>(work: Promise<T>): Promise<T> => {
      await vi.advanceTimersByTimeAsync(500);
      return work;
    };
    const c = createMockClient();
    const seen = new Map<string, string>();
    const finished = new Set<string>();
    const moved: string[] = [];
    for (let round = 0; round < 40; round += 1) {
      await vi.advanceTimersByTimeAsync(15_000);
      const { nodes } = await settle(c.agents.graph('run-acme-1'));
      for (const n of nodes) {
        if (n.finishedAt) finished.add(n.id);
        for (const d of await settle(c.runs.decisions('run-acme-1', { agentId: n.id }))) {
          if (d.id.endsWith('-report')) continue;
          const had = seen.get(d.id);
          if (had && had !== d.ts) moved.push(d.id);
          seen.set(d.id, d.ts);
        }
      }
    }
    expect(finished.size).toBeGreaterThan(0);
    expect(moved).toEqual([]);
  });
});

describe('demo proxy history', () => {
  it('returns entries only for the requested session', async () => {
    const c = createMockClient();
    const acme = await c.proxy.history('ses-acme');
    expect(acme.length).toBe(4);
    expect(acme.every((e) => !('sessionId' in e))).toBe(true);

    const created = await c.sessions.create({
      name: 'Fresh session',
      client: 'Example',
      scope: [],
      targets: ['https://example.com'],
    });
    expect(await c.proxy.history(created.id)).toEqual([]);
  });
});

describe('demo interception rules', () => {
  it('returns rules only for the requested session', async () => {
    const c = createMockClient();
    const rule = await c.interceptions.createRule('ses-acme', { pattern: 'nmap' });
    const acme = await c.interceptions.listRules('ses-acme');
    const globex = await c.interceptions.listRules('ses-globex');
    expect(acme).toHaveLength(1);
    expect(acme[0]!.id).toBe(rule.id);
    expect(acme[0]!.sessionId).toBe('ses-acme');
    expect(globex).toEqual([]);
  });
});
