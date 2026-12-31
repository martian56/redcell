import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Finding } from '@redcell/api-client';
import { csvCell, downloadCsv, FINDING_CSV_HEADERS, findingsToCsv, toCsv } from './csv';

const baseFinding: Finding = {
  id: 'RC-001',
  sessionId: 'ses-1',
  title: 'SQL injection',
  severity: 'critical',
  cvss: 9.8,
  cwe: 'CWE-89',
  location: '/api/v2/search',
  status: 'verified',
  createdAt: '2026-12-01T09:00:00Z',
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('csvCell', () => {
  it('returns plain values unchanged and maps nullish values to empty string', () => {
    expect(csvCell('hello')).toBe('hello');
    expect(csvCell('CWE-89')).toBe('CWE-89');
    expect(csvCell('/search?q=1')).toBe('/search?q=1');
    expect(csvCell(0)).toBe('0');
    expect(csvCell(null)).toBe('');
    expect(csvCell(undefined)).toBe('');
  });

  it('quotes fields with commas, double quotes, and line breaks per RFC 4180', () => {
    expect(csvCell('a,b')).toBe('"a,b"');
    expect(csvCell('say "hi"')).toBe('"say ""hi"""');
    expect(csvCell('line1\nline2')).toBe('"line1\nline2"');
    expect(csvCell('line1\r\nline2')).toBe('"line1\r\nline2"');
  });

  it('prefixes formula trigger characters with a single quote', () => {
    expect(csvCell('=SUM(A1:A2)')).toBe("'=SUM(A1:A2)");
    expect(csvCell('+cmd')).toBe("'+cmd");
    expect(csvCell('-1+2')).toBe("'-1+2");
    expect(csvCell('@SUM(1,2)')).toBe('"\'@SUM(1,2)"');
    expect(csvCell('\t=1')).toBe("'\t=1");
    expect(csvCell('\r=1')).toBe('"\'\r=1"');
    expect(csvCell('=1,"2"')).toBe('"\'=1,""2"""');
  });
});

describe('toCsv', () => {
  it('joins rows with CRLF', () => {
    expect(
      toCsv([
        ['a', 'b'],
        ['c,d', 'e'],
      ]),
    ).toBe('a,b\r\n"c,d",e');
  });
});

describe('findingsToCsv', () => {
  it('emits only the header row when there are no findings', () => {
    expect(findingsToCsv([])).toBe(FINDING_CSV_HEADERS.join(','));
  });

  it('exports expected columns with RFC 4180 escaping and formula neutralization', () => {
    const csv = findingsToCsv([
      {
        ...baseFinding,
        title: '=cmd|"/C calc"!A0, line1\nline2',
        cvss: 0,
        cwe: null,
        status: 'accepted_risk',
        retestStatus: 'reproducible',
      },
    ]);
    const header = FINDING_CSV_HEADERS.join(',');
    expect(csv).toBe(
      `${header}\r\nRC-001,critical,0.0,,"'=cmd|""/C calc""!A0, line1\nline2",/api/v2/search,Accepted Risk,Reproducible,2026-12-01T09:00:00Z`,
    );
  });
});

describe('downloadCsv', () => {
  it('creates a UTF-8 CSV blob, triggers download with the given filename, and revokes the URL', async () => {
    vi.useFakeTimers();
    let capturedBlob: Blob | null = null;
    const createObjectURL = vi.spyOn(URL, 'createObjectURL').mockImplementation((obj) => {
      capturedBlob = obj as Blob;
      return 'blob:findings-csv';
    });
    const revokeObjectURL = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    let downloadedName = '';
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloadedName = this.download;
    });

    downloadCsv('findings-ses-1.csv', 'ID,Title\r\nRC-1,Test');

    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(capturedBlob).not.toBeNull();
    expect(capturedBlob!.type).toBe('text/csv;charset=utf-8');
    const bytes = new Uint8Array(await capturedBlob!.arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(new TextDecoder().decode(bytes)).toBe('ID,Title\r\nRC-1,Test');
    expect(click).toHaveBeenCalledTimes(1);
    expect(downloadedName).toBe('findings-ses-1.csv');
    expect(revokeObjectURL).not.toHaveBeenCalled();

    vi.runAllTimers();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:findings-csv');
  });
});
