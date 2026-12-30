import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  createHttpClient,
  createMockClient,
  type Finding,
  type FindingStatus,
  type UpdateFindingInput,
} from '@redcell/api-client';

function stubFetch() {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      calls.push({ url: String(input), init });
      return new Response(JSON.stringify({ id: 'RC-1' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }),
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('finding types and HTTP client', () => {
  it('supports fixed and accepted_risk statuses and new nullable fields', () => {
    const statuses: FindingStatus[] = [
      'candidate',
      'verified',
      'dismissed',
      'inconclusive',
      'fixed',
      'accepted_risk',
    ];
    expect(statuses).toHaveLength(6);

    const finding: Finding = {
      id: 'RC-1',
      sessionId: 'ses-acme',
      runId: null,
      title: 'Manual finding',
      severity: 'medium',
      cvss: 5.5,
      location: '/login',
      status: 'accepted_risk',
      description: 'Accepted by operator',
      createdBy: 'admin',
      updatedAt: null,
      createdAt: '2026-12-29T00:00:00.000Z',
    };
    expect(finding.runId).toBeNull();
    expect(finding.description).toBe('Accepted by operator');
  });

  it('sends POST /sessions/{sid}/findings on create', async () => {
    const calls = stubFetch();
    const client = createHttpClient('http://localhost:8000/api/v1', 'ws://localhost:8000/ws');
    await client.findings.create('ses-acme', {
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.2,
      location: '/search',
      description: 'Unsanitized query param',
    });
    expect(calls).toHaveLength(1);
    expect(calls[0]?.url).toBe('http://localhost:8000/api/v1/sessions/ses-acme/findings');
    expect(calls[0]?.init?.method).toBe('POST');
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual({
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.2,
      location: '/search',
      description: 'Unsanitized query param',
    });
  });

  it('sends PATCH /findings/{id} preserving omitted fields and explicit nulls', async () => {
    const calls = stubFetch();
    const client = createHttpClient('http://localhost:8000/api/v1', 'ws://localhost:8000/ws');
    const patch: UpdateFindingInput = {
      title: 'Updated title',
      description: null,
      remediation: undefined,
    };
    await client.findings.update('RC-1', patch);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.url).toBe('http://localhost:8000/api/v1/findings/RC-1');
    expect(calls[0]?.init?.method).toBe('PATCH');
    const body = JSON.parse(String(calls[0]?.init?.body)) as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual(['description', 'title']);
    expect(body['title']).toBe('Updated title');
    expect(body['description']).toBeNull();
  });

  it('sends GET /findings/{id}/history on history', async () => {
    const calls = stubFetch();
    const client = createHttpClient('http://localhost:8000/api/v1', 'ws://localhost:8000/ws');
    await client.findings.history('RC-1');
    expect(calls).toHaveLength(1);
    expect(calls[0]?.url).toBe('http://localhost:8000/api/v1/findings/RC-1/history');
    expect(calls[0]?.init?.method).toBeUndefined();
  });
});

describe('mock client findings parity', () => {
  it('creates a manual finding with runId null, actor, defaults, and created history', async () => {
    const client = createMockClient();
    await client.auth.login('alice', 'pw');
    const created = await client.findings.create('ses-acme', {
      title: '  Missing HSTS  ',
      severity: 'medium',
      location: ' https://app.acme-corp.io ',
      description: 'Header missing',
    });
    expect(created.runId).toBeNull();
    expect(created.createdBy).toBe('alice');
    expect(created.title).toBe('Missing HSTS');
    expect(created.cvss).toBe(5.5);
    expect(created.status).toBe('candidate');
    expect(created.updatedAt).toBeNull();

    const hist = await client.findings.history(created.id);
    expect(hist).toHaveLength(1);
    expect(hist[0]?.action).toBe('created');
    expect(hist[0]?.actor).toBe('alice');
    expect(hist[0]?.changes['title']).toEqual({ from: null, to: 'Missing HSTS' });
  });

  it('applies partial updates, explicit nulls, and ignores no-ops', async () => {
    const client = createMockClient();
    const f = await client.findings.create('ses-acme', {
      title: 'SQLi',
      severity: 'high',
      cvss: 8.0,
      location: '/search',
      description: 'Initial',
      remediation: 'Parameterize',
    });

    const edited = await client.findings.update(f.id, { title: 'Blind SQLi', cvss: 8.8 });
    expect(edited.title).toBe('Blind SQLi');
    expect(edited.cvss).toBe(8.8);
    expect(edited.description).toBe('Initial');
    expect(edited.remediation).toBe('Parameterize');
    expect(edited.updatedAt).toBeTruthy();

    const cleared = await client.findings.update(f.id, { description: null });
    expect(cleared.description).toBeNull();
    expect(cleared.remediation).toBe('Parameterize');

    const histBefore = await client.findings.history(f.id);
    const noop = await client.findings.update(f.id, { title: '  Blind SQLi  ', cvss: 8.8 });
    const histAfter = await client.findings.history(f.id);
    expect(noop.updatedAt).toBe(cleared.updatedAt);
    expect(histAfter).toHaveLength(histBefore.length);
  });

  it('validates title, severity, CVSS bounds, NaN, infinity, and vector', async () => {
    const client = createMockClient();
    const f = await client.findings.create('ses-acme', { title: 'Valid', severity: 'low' });

    await expect(client.findings.create('ses-nope', { title: 'X', severity: 'low' })).rejects.toMatchObject({
      status: 404,
      detail: 'session not found',
    });
    await expect(client.findings.create('ses-acme', { title: '   ', severity: 'low' })).rejects.toThrow();
    await expect(client.findings.update(f.id, { title: '' })).rejects.toThrow();
    await expect(client.findings.update(f.id, { cvss: -0.1 })).rejects.toThrow();
    await expect(client.findings.update(f.id, { cvss: 10.1 })).rejects.toThrow();
    await expect(client.findings.update(f.id, { cvss: Number.NaN })).rejects.toThrow();
    await expect(client.findings.update(f.id, { cvss: Number.POSITIVE_INFINITY })).rejects.toThrow();
    await expect(client.findings.update(f.id, { cvssVector: 'CVSS:3.1/BAD' })).rejects.toThrow();
    await expect(client.findings.history('RC-missing')).rejects.toThrow();
  });

  it('records status, verify, and merge audit history deterministically', async () => {
    const client = createMockClient();
    const primary = await client.findings.create('ses-acme', { title: 'XSS', severity: 'medium', location: '/x' });
    const dup = await client.findings.create('ses-acme', { title: 'XSS dup', severity: 'medium', location: '/x' });

    await client.findings.verify(primary.id);
    await client.findings.verify(primary.id);
    await client.findings.setStatus(primary.id, 'fixed');
    await client.findings.setStatus(primary.id, 'fixed');
    await client.findings.setStatus(primary.id, 'accepted_risk');

    const pHist = await client.findings.history(primary.id);
    expect(pHist.map((h) => h.action)).toEqual([
      'created',
      'status_changed',
      'status_changed',
      'status_changed',
    ]);
    expect(pHist[1]?.changes['status']).toEqual({ from: 'candidate', to: 'verified' });
    expect(pHist[2]?.changes['status']).toEqual({ from: 'verified', to: 'fixed' });
    expect(pHist[3]?.changes['status']).toEqual({ from: 'fixed', to: 'accepted_risk' });

    await client.findings.merge(primary.id, [dup.id]);
    const dupAfter = await client.findings.get(dup.id);
    expect(dupAfter.status).toBe('dismissed');
    const dupHist = await client.findings.history(dup.id);
    expect(dupHist.map((h) => h.action)).toEqual(['created', 'status_changed']);
    expect(dupHist[1]?.changes['status']).toEqual({ from: 'candidate', to: 'dismissed' });
  });

  it('computes CVSS v3.1 base scores identically to the backend', async () => {
    const client = createMockClient();
    const f = await client.findings.create('ses-acme', {
      title: 'RCE',
      severity: 'critical',
      cvssVector: 'cvss:3.1/av:n/ac:l/pr:n/ui:n/s:u/c:h/i:h/a:h',
    });
    expect(f.cvss).toBe(9.8);
    expect(f.cvssVector).toBe('CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H');

    const updated = await client.findings.update(f.id, {
      cvssVector: 'CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:L/I:L/A:N',
    });
    expect(updated.cvss).toBe(6.4);

    const hist = await client.findings.history(f.id);
    expect(hist[0]?.action).toBe('created');
    expect(hist[0]?.changes['cvss_vector']).toEqual({
      from: null,
      to: 'CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H',
    });
    expect('cvssVector' in (hist[0]?.changes ?? {})).toBe(false);
    expect(hist[1]?.action).toBe('edited');
    expect(hist[1]?.changes['cvss_vector']).toEqual({
      from: 'CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H',
      to: 'CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:C/C:L/I:L/A:N',
    });
    expect('cvssVector' in (hist[1]?.changes ?? {})).toBe(false);
  });

  it('refuses a score that contradicts the stored vector', async () => {
    const client = createMockClient();
    const f = await client.findings.create('ses-acme', {
      title: 'RCE',
      severity: 'critical',
      cvssVector: 'CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H',
    });
    await expect(client.findings.update(f.id, { cvss: 5 })).rejects.toMatchObject({ status: 422 });
    const cleared = await client.findings.update(f.id, { cvss: 5, cvssVector: null });
    expect(cleared.cvss).toBe(5);
    expect(cleared.cvssVector).toBeNull();
  });

  it('includes seeded description, fixed, and accepted_risk fixtures', async () => {
    const client = createMockClient();
    const findings = await client.findings.list('ses-acme');
    expect(findings.some((f) => Boolean(f.description))).toBe(true);
    expect(findings.some((f) => f.status === 'fixed')).toBe(true);
    expect(findings.some((f) => f.status === 'accepted_risk')).toBe(true);
  });

  it('rounds halfway CVSS values with half-to-even parity to the backend', async () => {
    const client = createMockClient();
    const created = await client.findings.create('ses-acme', {
      title: 'Rounding check',
      severity: 'high',
      cvss: 8.25,
    });
    expect(created.cvss).toBe(8.2);

    const cases: Array<[number, number]> = [
      [0.05, 0.1],
      [0.15, 0.1],
      [1.15, 1.1],
      [8.35, 8.3],
      [9.45, 9.4],
      [9.95, 9.9],
    ];
    for (const [input, expected] of cases) {
      const updated = await client.findings.update(created.id, { cvss: input });
      expect(updated.cvss).toBe(expected);
    }
  });

  it('normalizes CWE strings with parity to the backend', async () => {
    const client = createMockClient();
    for (const raw of ['CWE-89', '89', 'CWE-89: SQL injection', 'CWE-CWE-89']) {
      const f = await client.findings.create('ses-acme', {
        title: `CWE test ${raw}`,
        severity: 'high',
        cwe: raw,
      });
      expect(f.cwe).toBe('CWE-89');
    }
    const custom = await client.findings.create('ses-acme', {
      title: 'Custom CWE',
      severity: 'low',
      cwe: 'custom-label',
    });
    expect(custom.cwe).toBe('custom-label');
  });

  it('validates optional CVSS metrics with parity to the backend', async () => {
    const client = createMockClient();
    const base = 'CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H';
    const valid = `${base}/E:P/RL:O/RC:C/CR:H/MAC:L/MI:H`;
    const created = await client.findings.create('ses-acme', {
      title: 'Optional metrics',
      severity: 'critical',
      cvssVector: valid.toLowerCase(),
    });
    expect(created.cvssVector).toBe(valid);

    for (const bad of [`${base}/FOO:BAR`, `${base}/E:Z`, `${base}/RL:BAD`, `${base}/MAC:P`]) {
      await expect(client.findings.update(created.id, { cvssVector: bad })).rejects.toThrow();
    }
  });

  it('derives mock session findingsCount and severityCounts from actual finding rows', async () => {
    const expectedCounts = (all: Finding[]) => {
      const rows = all.filter((row) => !['dismissed', 'fixed', 'accepted_risk'].includes(row.status));
      const severityCounts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
      for (const row of rows) severityCounts[row.severity] += 1;
      return { findingsCount: rows.length, severityCounts };
    };

    const client = createMockClient();
    const sessions = await client.sessions.list();

    for (const sid of ['ses-acme', 'ses-globex']) {
      const rows = await client.findings.list(sid);
      const expected = expectedCounts(rows);
      const fetched = await client.sessions.get(sid);
      const listed = sessions.find((s) => s.id === sid);
      expect(fetched.findingsCount).toBe(expected.findingsCount);
      expect(fetched.severityCounts).toEqual(expected.severityCounts);
      expect(listed?.findingsCount).toBe(expected.findingsCount);
      expect(listed?.severityCounts).toEqual(expected.severityCounts);
    }

    const created = await client.findings.create('ses-acme', {
      title: 'Count check',
      severity: 'high',
    });
    const afterCreateRows = await client.findings.list('ses-acme');
    const afterCreateExpected = expectedCounts(afterCreateRows);
    const afterCreate = await client.sessions.get('ses-acme');
    expect(afterCreate.findingsCount).toBe(afterCreateExpected.findingsCount);
    expect(afterCreate.severityCounts).toEqual(afterCreateExpected.severityCounts);

    await client.findings.update(created.id, { severity: 'medium' });
    const afterEditRows = await client.findings.list('ses-acme');
    const afterEditExpected = expectedCounts(afterEditRows);
    const afterEdit = await client.sessions.get('ses-acme');
    expect(afterEdit.findingsCount).toBe(afterEditExpected.findingsCount);
    expect(afterEdit.severityCounts).toEqual(afterEditExpected.severityCounts);

    const listedAfter = (await client.sessions.list()).find((s) => s.id === 'ses-acme');
    expect(listedAfter?.findingsCount).toBe(afterEditExpected.findingsCount);
    expect(listedAfter?.severityCounts).toEqual(afterEditExpected.severityCounts);

    for (const status of ['dismissed', 'fixed', 'accepted_risk'] as const) {
      await client.findings.setStatus(created.id, status);
      const closed = await client.sessions.get('ses-acme');
      expect(closed.findingsCount).toBe(afterEditExpected.findingsCount - 1);
      expect(closed.severityCounts.medium).toBe(afterEditExpected.severityCounts.medium - 1);
      await client.findings.setStatus(created.id, 'verified');
      expect((await client.sessions.get('ses-acme')).findingsCount).toBe(afterEditExpected.findingsCount);
    }
  });
});
