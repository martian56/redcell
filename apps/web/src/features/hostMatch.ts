import type { CoverageHostEntry, Finding, Host, LootItem } from '@redcell/api-client';

export interface HostAddress {
  name: string;
  port: number | null;
}

const LOOPBACK = 'localhost';

export function normalizeHostName(name: string): string {
  const n = name.trim().toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
  if (n === 'localhost' || n === '::1' || /^127(\.\d{1,3}){3}$/.test(n)) return LOOPBACK;
  return n;
}

const DEFAULT_PORTS: Record<string, number> = { 'http:': 80, 'https:': 443, 'ws:': 80, 'wss:': 443, 'ftp:': 21 };

export function parseAddress(text: string | null | undefined): HostAddress | null {
  const token = (text ?? '').trim().split(/\s+/)[0] ?? '';
  if (!token) return null;
  const hasScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(token);
  let url: URL;
  try {
    url = new URL(hasScheme ? token : `tcp://${token}`);
  } catch {
    return null;
  }
  if (!url.hostname) return null;
  const explicit = url.port ? Number(url.port) : null;
  const port = explicit ?? (hasScheme ? (DEFAULT_PORTS[url.protocol] ?? null) : null);
  return { name: normalizeHostName(url.hostname), port };
}

function hostNames(host: Host): Set<string> {
  const names = new Set<string>();
  const parsed = parseAddress(host.host);
  if (parsed) names.add(parsed.name);
  if (host.ip) names.add(normalizeHostName(host.ip));
  return names;
}

export function locationMatchesHost(location: string | null | undefined, host: Host): boolean {
  const loc = parseAddress(location);
  if (!loc) return false;
  if (!hostNames(host).has(loc.name)) return false;
  const own = parseAddress(host.host);
  if (own?.port != null && loc.port != null) return own.port === loc.port;
  return true;
}

export function findingsForHost(findings: Finding[], host: Host): Finding[] {
  return findings.filter((f) => locationMatchesHost(f.location, host));
}

function shortName(host: Host): string | null {
  const parsed = parseAddress(host.host);
  if (!parsed || /^[\d.]+$/.test(parsed.name) || parsed.name.includes(':')) return null;
  const first = parsed.name.split('.')[0];
  return first && first !== parsed.name ? first : null;
}

export function lootForHost(loot: LootItem[], host: Host): LootItem[] {
  const names = hostNames(host);
  const short = shortName(host);
  const fieldMatches = (field: string) => {
    const value = field.trim();
    if (!value) return false;
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(value) || /^[^\s/@]+:\d+/.test(value)) {
      return locationMatchesHost(value, host);
    }
    if (short !== null && normalizeHostName(value) === short) return true;
    return value.split(/[\s,;()]+/).some((t) => t !== '' && names.has(normalizeHostName(t)));
  };
  return loot.filter((l) => fieldMatches(l.source) || fieldMatches(l.label));
}

export function coverageForHost(entries: CoverageHostEntry[], host: Host): CoverageHostEntry | null {
  const byId = entries.find((e) => e.hostId === host.id);
  if (byId) return byId;
  const own = parseAddress(host.host)?.name;
  return entries.find((e) => own != null && parseAddress(e.host)?.name === own) ?? null;
}
