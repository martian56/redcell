import { describe, expect, it } from 'vitest';
import { shellQuote, toCurl } from './curl';

describe('shellQuote', () => {
  it('single-quotes values and escapes embedded single quotes', () => {
    expect(shellQuote("it's")).toBe("'it'\\''s'");
    expect(shellQuote("''")).toBe("''\\'''\\'''");
  });

  it('neutralizes shell metacharacters and newlines inside single quotes', () => {
    expect(shellQuote('$(id)`whoami`;rm -rf /')).toBe("'$(id)`whoami`;rm -rf /'");
    expect(shellQuote('line1\nline2')).toBe("'line1\nline2'");
    expect(shellQuote('a\tb')).toBe("'a\tb'");
  });

  it('escapes CR, NUL, and control characters using ANSI-C quoting', () => {
    expect(shellQuote("a\rb\x00\x1b[31m'\\")).toBe("$'a\\rb\\x00\\x1b[31m\\'\\\\'");
    expect(shellQuote('a\r\nb\t\x7f')).toBe("$'a\\r\\nb\\t\\x7f'");
  });
});

describe('toCurl', () => {
  it('builds a GET command without headers or body', () => {
    expect(toCurl({ method: 'GET', url: 'https://target.example/api/items?a=1' })).toBe(
      "curl 'https://target.example/api/items?a=1'",
    );
  });

  it('keeps -X GET when a GET request has a recorded body', () => {
    expect(toCurl({ method: 'GET', url: 'https://target.example/search', requestBody: 'q=1' })).toBe(
      "curl -X 'GET' --data-raw 'q=1' 'https://target.example/search'",
    );
  });

  it('builds a POST command with --data-raw and escaped single quote', () => {
    expect(
      toCurl({
        method: 'POST',
        url: 'https://target.example/login',
        requestBody: "user=o'brien&note=$(id)",
      }),
    ).toBe("curl -X 'POST' --data-raw 'user=o'\\''brien&note=$(id)' 'https://target.example/login'");
  });

  it('includes two headers and omits Host and Content-Length case-insensitively', () => {
    expect(
      toCurl({
        method: 'POST',
        url: 'https://target.example/api',
        requestHeaders: [
          'POST /api HTTP/1.1',
          'Host: target.example',
          'content-length: 42',
          ':authority: target.example',
          'GET http://proxy.example/abs HTTP/1.1',
          'Content-Type: application/json',
          'Referer: https://target.example:8443/home',
          '',
        ].join('\r\n'),
        requestBody: '{"ok":true}',
      }),
    ).toBe(
      "curl -X 'POST' -H 'Content-Type: application/json' -H 'Referer: https://target.example:8443/home' --data-raw '{\"ok\":true}' 'https://target.example/api'",
    );
  });

  it('handles empty header values and leading @ or - in request bodies', () => {
    expect(
      toCurl({
        method: 'put',
        url: 'https://target.example/item',
        requestHeaders: 'X-Empty:\nX-Flag: 1',
        requestBody: '@/etc/passwd',
      }),
    ).toBe("curl -X 'PUT' -H 'X-Empty:' -H 'X-Flag: 1' --data-raw '@/etc/passwd' 'https://target.example/item'");
  });

  it('escapes multiline and binary control-character bodies safely', () => {
    expect(
      toCurl({
        method: 'POST',
        url: 'https://target.example/raw',
        requestBody: 'a=1\nb=2',
      }),
    ).toBe("curl -X 'POST' --data-raw 'a=1\nb=2' 'https://target.example/raw'");

    expect(
      toCurl({
        method: 'POST',
        url: 'https://target.example/bin',
        requestBody: 'a\x00b\r\nc\x1b[2J',
      }),
    ).toBe("curl -X 'POST' --data-raw $'a\\x00b\\r\\nc\\x1b[2J' 'https://target.example/bin'");
  });

  it('guards against leading dashes in the URL', () => {
    expect(toCurl({ method: 'GET', url: '--evil' })).toBe("curl -- '--evil'");
  });

  it('returns null for non-HTTP rows and blank URLs', () => {
    expect(toCurl({ method: 'NMAP_SCAN', url: '10.0.0.5' })).toBeNull();
    expect(toCurl({ method: 'nuclei_scan', url: 'https://target.example' })).toBeNull();
    expect(toCurl({ method: 'WEB_DISCOVER', url: 'https://target.example' })).toBeNull();
    expect(toCurl({ method: '', url: 'https://target.example' })).toBeNull();
    expect(toCurl({ method: 'GET', url: '   ' })).toBeNull();
  });
});
