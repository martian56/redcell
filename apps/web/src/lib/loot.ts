import type { LootKind } from '@redcell/api-client';

export const LOOT_KIND_TONE: Record<LootKind, string> = {
  credential: 'var(--color-accent)',
  token: 'var(--color-med)',
  hash: 'var(--color-low)',
  file: 'var(--color-live)',
  key: 'var(--color-high)',
  other: 'var(--color-info)',
};
