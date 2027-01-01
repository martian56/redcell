import type { SessionKind } from '@redcell/api-client';

export const KIND_OPTIONS: { value: SessionKind; label: string }[] = [
  { value: 'general', label: 'General' },
  { value: 'network', label: 'Network' },
  { value: 'osint', label: 'OSINT' },
  { value: 'code', label: 'Code' },
  { value: 'mobile', label: 'Mobile' },
];

export function kindLabel(kind: string): string {
  return KIND_OPTIONS.find((k) => k.value === kind)?.label ?? kind;
}
