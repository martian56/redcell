import { describe, expect, it } from 'vitest';
import type { CoverageHostEntry, Finding, Host, LootItem } from '@redcell/api-client';
import {
  coverageForHost,
  findingsForHost,
  locationMatchesHost,
  lootForHost,
  normalizeHostName,
  parseAddress,
} from './hostMatch';

function host(over: Partial<Host> = {}): Host {
  return { id: 'h1', sessionId: 's1', host: 'app.acme-corp.io', ip: '203.0.113.24', ports: [], tech: [], source: 'nmap', ...over };
}

function finding(id: string, location: string): Finding {
  return {
    id, sessionId: 's1', title: id, severity: 'high', cvss: 7, location, status: 'candidate', createdAt: '2026-12-01T09:00:00Z',
  };
}

function loot(id: string, over: Partial<LootItem>): LootItem {
  return { id, sessionId: 's1', kind: 'credential', label: '', value: 'x', source: '', ts: '2026-12-01T09:00:00Z', ...over };
}

describe('normalizeHostName', () => {
  it('treats loopback spellings as one host', () => {
    expect(normalizeHostName('LOCALHOST')).toBe('localhost');
    expect(normalizeHostName('127.0.0.1')).toBe('localhost');
    expect(normalizeHostName('[::1]')).toBe('localhost');
    expect(normalizeHostName('10.0.0.1')).toBe('10.0.0.1');
  });

  it('accepts every loopback address and a dot at the end', () => {
    expect(normalizeHostName('127.0.0.53')).toBe('localhost');
    expect(normalizeHostName('App.io.')).toBe('app.io');
  });
});

describe('parseAddress', () => {
  it('reads IPv6 addresses', () => {
    expect(parseAddress('[2001:db8::1]:22')).toEqual({ name: '2001:db8::1', port: 22 });
    expect(parseAddress('[::1]:8080')).toEqual({ name: 'localhost', port: 8080 });
  });

  it('knows the default port of some schemes only', () => {
    expect(parseAddress('wss://a.io')).toEqual({ name: 'a.io', port: 443 });
    expect(parseAddress('gopher://a.io')).toEqual({ name: 'a.io', port: null });
  });

  it('reads host and port from urls and bare host:port', () => {
    expect(parseAddress('https://App.acme-corp.io/login?x=1')).toEqual({ name: 'app.acme-corp.io', port: 443 });
    expect(parseAddress('http://127.0.0.1:8081/search')).toEqual({ name: 'localhost', port: 8081 });
    expect(parseAddress('10.0.3.9:22')).toEqual({ name: '10.0.3.9', port: 22 });
    expect(parseAddress('api.acme-corp.io/v2/orders')).toEqual({ name: 'api.acme-corp.io', port: null });
  });

  it('returns null for paths and empty text', () => {
    expect(parseAddress('/search?q=1')).toBeNull();
    expect(parseAddress('')).toBeNull();
    expect(parseAddress(undefined)).toBeNull();
  });
});

describe('locationMatchesHost', () => {
  it('matches on host name or ip', () => {
    expect(locationMatchesHost('https://app.acme-corp.io/login', host())).toBe(true);
    expect(locationMatchesHost('http://203.0.113.24:8443/', host())).toBe(true);
    expect(locationMatchesHost('https://api.acme-corp.io/', host())).toBe(false);
    expect(locationMatchesHost('https://sub.app.acme-corp.io/', host())).toBe(false);
  });

  it('matches localhost and 127.0.0.1 as the same host', () => {
    const local = host({ host: 'localhost', ip: undefined });
    expect(locationMatchesHost('http://127.0.0.1:8081/rest/products', local)).toBe(true);
    expect(locationMatchesHost('http://localhost/', local)).toBe(true);
  });

  it('requires the port when the host entry names one', () => {
    const local = host({ host: 'localhost:8081', ip: undefined });
    expect(locationMatchesHost('http://127.0.0.1:8081/x', local)).toBe(true);
    expect(locationMatchesHost('http://localhost:3000/x', local)).toBe(false);
    expect(locationMatchesHost('localhost/admin', local)).toBe(true);
  });

  it('ignores text after the first token', () => {
    expect(locationMatchesHost('https://app.acme-corp.io/search (q param)', host())).toBe(true);
  });
});

describe('findingsForHost', () => {
  it('keeps only findings on the host', () => {
    const list = [finding('f1', 'https://app.acme-corp.io/a'), finding('f2', 'https://api.acme-corp.io/b'), finding('f3', '/c')];
    expect(findingsForHost(list, host()).map((f) => f.id)).toEqual(['f1']);
  });
});

describe('lootForHost', () => {
  it('ties loot by source or label naming the host, its ip or short name', () => {
    const h = host({ host: 'web-01.internal.acme-corp.io', ip: '10.0.3.9' });
    const items = [
      loot('l1', { source: 'web-01' }),
      loot('l2', { source: 'http://10.0.3.9/backup.zip' }),
      loot('l3', { label: 'ssh key from 10.0.3.9' }),
      loot('l4', { label: 'admin@acme-corp.io', source: 'users_dump.csv' }),
      loot('l5', { source: 'web-012' }),
    ];
    expect(lootForHost(items, h).map((l) => l.id)).toEqual(['l1', 'l2', 'l3']);
  });
});

describe('coverageForHost', () => {
  const entry = (over: Partial<CoverageHostEntry>): CoverageHostEntry => ({
    hostId: 'x', host: 'other', tools: [], hits: 0, tested: false, ...over,
  });

  it('prefers the host id and falls back to the name', () => {
    expect(coverageForHost([entry({ hostId: 'h1', hits: 3 })], host())?.hits).toBe(3);
    expect(coverageForHost([entry({ host: 'APP.acme-corp.io', hits: 2 })], host())?.hits).toBe(2);
    expect(coverageForHost([entry({})], host())).toBeNull();
  });
});
