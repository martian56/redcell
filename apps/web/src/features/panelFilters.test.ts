import { describe, expect, it } from 'vitest';
import type { Host, ProxyEntry } from '@redcell/api-client';
import { filterHosts, filterProxyEntries, hostSources, NO_STATUS, OTHER_METHOD } from './panelFilters';

const entry = (id: string, method: string, url: string, status = 200): ProxyEntry => ({
  id, method, url, status, length: '10', ts: '2026-12-01T09:00:00Z',
});

const entries = [
  entry('1', 'GET', 'http://localhost:8081/rest/products', 200),
  entry('2', 'post', 'http://localhost:8081/rest/user/login', 302),
  entry('3', 'OPTIONS', 'http://localhost:8081/rest/user/login', 404),
  entry('4', 'DELETE', 'http://localhost:8081/api/Baskets/1', 502),
  entry('5', 'GET', 'http://localhost:8081/api/unknown', 0),
];

describe('filterProxyEntries', () => {
  it('returns everything with no filter', () => {
    expect(filterProxyEntries(entries, '', '')).toHaveLength(5);
  });

  it('filters by method, case insensitive', () => {
    expect(filterProxyEntries(entries, 'POST', '').map((e) => e.id)).toEqual(['2']);
  });

  it('other keeps methods outside the common list', () => {
    expect(filterProxyEntries(entries, OTHER_METHOD, '').map((e) => e.id)).toEqual(['3']);
  });

  it('filters by url text and combines with method', () => {
    expect(filterProxyEntries(entries, '', ' LOGIN ').map((e) => e.id)).toEqual(['2', '3']);
    expect(filterProxyEntries(entries, 'POST', 'login').map((e) => e.id)).toEqual(['2']);
    expect(filterProxyEntries(entries, 'GET', 'login')).toEqual([]);
  });

  it('filters by status bucket and no status, combined with method and url', () => {
    expect(filterProxyEntries(entries, '', '', '2xx').map((e) => e.id)).toEqual(['1']);
    expect(filterProxyEntries(entries, '', '', '3xx').map((e) => e.id)).toEqual(['2']);
    expect(filterProxyEntries(entries, '', '', '4xx').map((e) => e.id)).toEqual(['3']);
    expect(filterProxyEntries(entries, '', '', '5xx').map((e) => e.id)).toEqual(['4']);
    expect(filterProxyEntries(entries, '', '', NO_STATUS).map((e) => e.id)).toEqual(['5']);
    expect(filterProxyEntries(entries, 'GET', 'unknown', NO_STATUS).map((e) => e.id)).toEqual(['5']);
    expect(filterProxyEntries(entries, 'POST', '', '2xx')).toEqual([]);
  });
});

const host = (id: string, source: string, over: Partial<Host> = {}): Host => ({
  id, sessionId: 's1', host: `${id}.acme.io`, ports: [], tech: [], source, ...over,
});

describe('hostSources', () => {
  it('lists distinct non empty sources in order', () => {
    const hosts = [host('a', 'subfinder'), host('b', 'nmap'), host('c', 'subfinder'), host('d', '')];
    expect(hostSources(hosts)).toEqual(['nmap', 'subfinder']);
  });
});

describe('filterHosts', () => {
  const hosts = [
    host('app', 'nmap', { tech: ['nginx'], ports: [{ port: 443, service: 'https' }] }),
    host('db', 'subfinder', { ip: '10.0.0.5', ports: [{ port: 5432, service: 'postgresql' }] }),
  ];

  it('filters by source', () => {
    expect(filterHosts(hosts, 'subfinder', '').map((h) => h.id)).toEqual(['db']);
  });

  it('matches text against name, ip, tech and services', () => {
    expect(filterHosts(hosts, '', 'nginx').map((h) => h.id)).toEqual(['app']);
    expect(filterHosts(hosts, '', '10.0.0').map((h) => h.id)).toEqual(['db']);
    expect(filterHosts(hosts, '', 'postgres').map((h) => h.id)).toEqual(['db']);
    expect(filterHosts(hosts, 'nmap', 'postgres')).toEqual([]);
  });
});
