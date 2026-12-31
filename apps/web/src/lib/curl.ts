import type { ProxyEntry } from '@redcell/api-client';

const HTTP_METHODS = new Set([
  'GET',
  'HEAD',
  'POST',
  'PUT',
  'PATCH',
  'DELETE',
  'OPTIONS',
  'TRACE',
  'CONNECT',
]);

const HEADER_NAME = /^[!#$%&'*+.^_`|~0-9a-z-]+$/i;
const DOT_SEGMENT = /\/(\.|%2e){1,2}(?=[/?#]|$)/i;
const SKIPPED_HEADERS = new Set(['host', 'content-length']);

function isUnsafeControl(code: number): boolean {
  return code === 0x0d || code === 0x7f || (code < 0x20 && code !== 0x09 && code !== 0x0a);
}

function hasUnsafeControl(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    if (isUnsafeControl(value.charCodeAt(i))) return true;
  }
  return false;
}

/** Quote a value for a POSIX shell; use ANSI-C `$'...'` if CR or control chars appear. */
export function shellQuote(value: string): string {
  if (!hasUnsafeControl(value)) {
    return `'${value.replace(/'/g, "'\\''")}'`;
  }
  let out = "$'";
  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i]!;
    const code = value.charCodeAt(i);
    if (ch === '\\') out += '\\\\';
    else if (ch === "'") out += '\\047';
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\t') out += '\\t';
    else if (isUnsafeControl(code)) out += `\\${code.toString(8).padStart(3, '0')}`;
    else out += ch;
  }
  return `${out}'`;
}

export type CurlRequest = Pick<ProxyEntry, 'method' | 'url' | 'requestHeaders' | 'requestBody'>;

/** Build a POSIX curl command from a captured HTTP request, or null for non-HTTP rows. */
export function toCurl(entry: CurlRequest): string | null {
  const method = entry.method.trim().toUpperCase();
  const url = entry.url.trim();
  if (!HTTP_METHODS.has(method) || !url) return null;

  const parts = ['curl'];
  const body = entry.requestBody || undefined;
  if (method === 'HEAD' && body === undefined) {
    parts.push('--head');
  } else if (method !== 'GET' || body !== undefined) {
    parts.push('-X', shellQuote(method));
  }

  if (entry.requestHeaders) {
    for (const rawLine of entry.requestHeaders.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line) continue;
      const colon = line.indexOf(':');
      if (colon <= 0) continue;
      const name = line.slice(0, colon).trim();
      if (!HEADER_NAME.test(name) || SKIPPED_HEADERS.has(name.toLowerCase())) continue;
      const value = line.slice(colon + 1).trim();
      parts.push('-H', shellQuote(value ? `${name}: ${value}` : `${name};`));
    }
  }

  if (body !== undefined) {
    parts.push('--data-raw', shellQuote(body));
  }

  if (/[[\]{}]/.test(url)) parts.push('--globoff');
  if (DOT_SEGMENT.test(url)) parts.push('--path-as-is');
  if (url.startsWith('-')) {
    parts.push('--');
  }
  parts.push(shellQuote(url));
  return parts.join(' ');
}
