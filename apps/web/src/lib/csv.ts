import type { Finding, RetestStatus } from '@redcell/api-client';
import { findingStatusLabel } from '@/features/findingStatus';

const FORMULA_PREFIX = /^[=+\-@\t\r]/;
const NEEDS_QUOTING = /[",\r\n]/;

const RETEST_LABELS: Record<RetestStatus, string> = {
  reproducible: 'Reproducible',
  fixed: 'Fixed',
  inconclusive: 'Inconclusive',
};

export const FINDING_CSV_HEADERS = [
  'ID',
  'Severity',
  'CVSS',
  'CWE',
  'Title',
  'Location',
  'Status',
  'Retest',
  'Created',
] as const;

export function csvCell(value: string | number | null | undefined): string {
  const raw = value == null ? '' : String(value);
  const safe = FORMULA_PREFIX.test(raw) ? `'${raw}` : raw;
  return NEEDS_QUOTING.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

export function toCsv(rows: readonly (readonly (string | number | null | undefined)[])[]): string {
  return rows.map((row) => row.map(csvCell).join(',')).join('\r\n');
}

export function findingsToCsv(findings: readonly Finding[]): string {
  const rows: (string | number | null | undefined)[][] = [
    [...FINDING_CSV_HEADERS],
    ...findings.map((f) => [
      f.id,
      f.severity,
      Number.isFinite(f.cvss) ? f.cvss.toFixed(1) : '',
      f.cwe ?? '',
      f.title,
      f.location,
      findingStatusLabel(f.status),
      f.retestStatus ? (RETEST_LABELS[f.retestStatus] ?? f.retestStatus) : '',
      f.createdAt,
    ]),
  ];
  return toCsv(rows);
}

export function downloadCsv(filename: string, csv: string): void {
  const blob = new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.style.display = 'none';
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}
