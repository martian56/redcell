import type { FindingStatus } from '@redcell/api-client';

export const FINDING_STATUSES: readonly FindingStatus[] = [
  'candidate',
  'verified',
  'inconclusive',
  'fixed',
  'accepted_risk',
  'dismissed',
];

export const FINDING_STATUS_LABELS: Record<FindingStatus, string> = {
  candidate: 'Candidate',
  verified: 'Verified',
  inconclusive: 'Inconclusive',
  fixed: 'Fixed',
  accepted_risk: 'Accepted Risk',
  dismissed: 'Dismissed',
};

export const FINDING_STATUS_COLORS: Record<FindingStatus, string> = {
  candidate: 'var(--tx-2)',
  verified: 'var(--ok)',
  inconclusive: 'var(--tx-2)',
  fixed: 'var(--color-low)',
  accepted_risk: 'var(--color-med)',
  dismissed: 'var(--tx-4)',
};

export const FINDING_FIELD_LABELS: Record<string, string> = {
  title: 'Title',
  severity: 'Severity',
  cvss: 'CVSS',
  cvssVector: 'CVSS Vector',
  cvss_vector: 'CVSS Vector',
  cwe: 'CWE',
  references: 'References',
  location: 'Location',
  description: 'Description',
  remediation: 'Remediation',
  status: 'Status',
};

export function findingStatusLabel(status: string): string {
  if (status in FINDING_STATUS_LABELS) {
    return FINDING_STATUS_LABELS[status as FindingStatus];
  }
  return status.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function findingStatusColor(status: string): string {
  if (status in FINDING_STATUS_COLORS) {
    return FINDING_STATUS_COLORS[status as FindingStatus];
  }
  return 'var(--tx-2)';
}
