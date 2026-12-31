import type { Host, ProxyEntry } from '@redcell/api-client';

export const PROXY_METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'] as const;
export const OTHER_METHOD = 'other';
export const PROXY_STATUS_BUCKETS = ['2xx', '3xx', '4xx', '5xx'] as const;
export const NO_STATUS = 'none';

export function filterProxyEntries(entries: ProxyEntry[], method: string, q: string, status = ''): ProxyEntry[] {
  const needle = q.trim().toLowerCase();
  const known = PROXY_METHODS as readonly string[];
  return entries.filter((p) => {
    const m = p.method.toUpperCase();
    if (method === OTHER_METHOD && known.includes(m)) return false;
    if (method !== '' && method !== OTHER_METHOD && m !== method) return false;
    if (status === NO_STATUS && p.status !== 0) return false;
    if (status !== '' && status !== NO_STATUS && Math.floor(p.status / 100) !== Number(status[0])) return false;
    return !needle || p.url.toLowerCase().includes(needle);
  });
}

export function hostSources(hosts: Host[]): string[] {
  return [...new Set(hosts.map((h) => h.source).filter((s) => s !== ''))].sort((a, b) => a.localeCompare(b));
}

export function filterHosts(hosts: Host[], source: string, q: string): Host[] {
  const needle = q.trim().toLowerCase();
  return hosts.filter((h) => {
    if (source && h.source !== source) return false;
    if (!needle) return true;
    const hay = [h.host, h.ip ?? '', h.source, ...h.tech, ...h.ports.flatMap((p) => [String(p.port), p.service, p.version ?? ''])];
    return hay.join(' ').toLowerCase().includes(needle);
  });
}
