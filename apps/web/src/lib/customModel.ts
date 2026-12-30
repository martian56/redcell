import type { AvailableModel, ProviderCatalogEntry, ProviderKeyStatus, Settings } from '@redcell/api-client';

export type ProviderRef = Pick<ProviderCatalogEntry, 'id' | 'label'>;

const MAX_LENGTH = 200;

export function customModelId(text: string): string | null {
  const id = text.trim();
  return id && [...id].length <= MAX_LENGTH && !/[\s\p{C}]/u.test(id) ? id : null;
}

export function customModel(provider: ProviderRef, model: string): AvailableModel {
  return { provider: provider.id, providerLabel: provider.label, model, inputPrice: null, outputPrice: null, context: null };
}

export function customModels(
  text: string,
  listed: Pick<AvailableModel, 'provider' | 'model'>[],
  providers: ProviderRef[],
  preferred?: string | null,
): AvailableModel[] {
  const id = customModelId(text);
  if (!id) return [];
  return [...providers]
    .sort((a, b) => Number(b.id === preferred) - Number(a.id === preferred))
    .filter((p) => !listed.some((m) => m.provider === p.id && m.model === id))
    .map((p) => customModel(p, id));
}

export function readyProviders(
  providers: ProviderCatalogEntry[],
  keys: ProviderKeyStatus[],
  llm: Settings['llm'] | undefined,
): ProviderRef[] {
  const ready = (p: ProviderCatalogEntry) => {
    const stored = keys.find((k) => k.providerId === p.id);
    if (stored?.unreadable) return false;
    const own = llm?.provider === p.id ? llm : undefined;
    if (p.id === 'custom') return !!(stored?.apiBase || own?.apiBase);
    return !p.needsKey || !!stored?.hasKey || !!own?.apiKey;
  };
  return providers
    .filter(ready)
    .sort((a, b) => Number(b.id === llm?.provider) - Number(a.id === llm?.provider));
}
