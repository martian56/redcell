import type { ApiClient } from '../client';
import type { EventMsg, KnowledgeEntry, ListQuery, Run } from '../types';

const DAY = 86_400_000;
const daysAgo = (days: number) => new Date(Date.now() - days * DAY).toISOString();

function entry(id: string, content: string, category: string, tags: string[], rest: Partial<KnowledgeEntry>): KnowledgeEntry {
  const at = daysAgo(3);
  return { id, content, category, tags, sourceSessions: [], confidence: 1, createdAt: at, updatedAt: at, ...rest };
}

export function mockKnowledge(): KnowledgeEntry[] {
  return [
    entry(
      'ke-1',
      'Search endpoints on Express and PostgreSQL that echo database errors were injectable. sqlmap found it faster with --technique=E and a low thread count.',
      'technique',
      ['express', 'sql-injection', 'sqlmap'],
      { source: 'run', externalId: 'run-initech-1', sourceSessions: ['ses-initech', 'ses-globex'], confidence: 0.7 },
    ),
    entry(
      'ke-2',
      'Brute forcing the login of an app with a lockout after five tries wasted most of the time budget. Check the lockout rule by hand before starting hydra.',
      'pitfall',
      ['brute-force', 'hydra'],
      { source: 'run', externalId: 'run-initech-1', sourceSessions: ['ses-initech'], confidence: 0.6 },
    ),
    entry(
      'ke-3',
      'WSTG-SESS-10 Testing JSON Web Tokens: check whether the server accepts alg none, weak signing keys and swapped algorithms.',
      'reference',
      ['jwt'],
      { source: 'owasp-wstg', externalId: 'WSTG-SESS-10', license: 'CC BY-SA 4.0' },
    ),
    entry('ke-4', 'Ask for a test account of each role before looking for access control problems.', 'technique', ['idor'], {}),
  ];
}

export function knowledgeEvents(entries: KnowledgeEntry[], runs: Run[]): EventMsg[] {
  return runs
    .filter((r) => r.kind !== 'planning' && r.status !== 'queued')
    .flatMap((r) => {
      const used = entries.slice(0, 3).map((e) => ({
        id: e.id, text: e.content.slice(0, 200), category: e.category, source: e.source ?? null,
      }));
      if (!used.length) return [];
      return [{
        id: `ev-knowledge-${r.id}`,
        ts: r.startedAt,
        runId: r.id,
        source: 'orchestrator',
        type: 'knowledge' as const,
        text: JSON.stringify({ stage: 'plan', objective: r.name, entries: used }),
      }];
    });
}

const originOf = (e: KnowledgeEntry) => (!e.source ? 'operator' : e.source === 'run' ? 'learned' : 'imported');

export function createKnowledgeMock(
  entries: KnowledgeEntry[],
  delay: (ms?: number) => Promise<void>,
): Pick<ApiClient['memory'], 'knowledge' | 'knowledgeCount' | 'knowledgeEntry' | 'createKnowledge' | 'updateKnowledge' | 'deleteKnowledge'> {
  let created = 0;
  const find = (id: string) => {
    const found = entries.find((e) => e.id === id);
    if (!found) throw Object.assign(new Error('404 knowledge entry not found'), { status: 404 });
    return found;
  };
  const matching = ({ origin, category, q }: ListQuery = {}) =>
    entries.filter(
      (e) =>
        (!origin || originOf(e) === origin) &&
        (!category || e.category === category) &&
        (!q || e.content.toLowerCase().includes(q.toLowerCase())),
    );
  return {
    async knowledge(params) {
      await delay();
      const from = params?.offset ?? 0;
      return structuredClone(matching(params).slice(from, from + (params?.limit ?? 50)));
    },
    async knowledgeCount(params) {
      await delay();
      return { total: matching(params).length };
    },
    async knowledgeEntry(id) {
      await delay();
      return structuredClone(find(id));
    },
    async createKnowledge(input) {
      await delay();
      const now = new Date().toISOString();
      const row = entry(`ke-mock-${++created}`, input.content, input.category ?? 'technique', input.tags ?? [], {
        confidence: input.confidence ?? 1, createdAt: now, updatedAt: now,
      });
      entries.unshift(row);
      return structuredClone(row);
    },
    async updateKnowledge(id, input) {
      await delay();
      const changes = Object.fromEntries(Object.entries(input).filter(([, v]) => v !== undefined));
      return structuredClone(Object.assign(find(id), changes, { updatedAt: new Date().toISOString() }));
    },
    async deleteKnowledge(id) {
      await delay();
      const at = entries.findIndex((e) => e.id === id);
      if (at >= 0) entries.splice(at, 1);
    },
  };
}
