import { describe, expect, it } from 'vitest';
import type { ProviderCatalogEntry, Settings } from '@redcell/api-client';
import { customModelId, customModels, readyProviders } from './customModel';

const provider = (id: string, needsKey = true): ProviderCatalogEntry => ({ id, label: id.toUpperCase(), models: [], needsKey });
const llm = (over: Partial<Settings['llm']>) => ({ provider: 'moonshot', model: 'm', apiKey: '', reasoningEffort: 'high', ...over }) as Settings['llm'];

describe('customModelId', () => {
  it('trims the text and refuses what cannot be an id', () => {
    expect(customModelId('  vendor/text-model:free ')).toBe('vendor/text-model:free');
    expect(customModelId('x'.repeat(200))).toHaveLength(200);
    expect(customModelId('\u{20BB7}'.repeat(200))).not.toBeNull();
    expect(customModelId('\u{20BB7}'.repeat(201))).toBeNull();
    for (const bad of ['', '   ', 'text model', 'text\u0000model', 'text\u200bmodel', 'x'.repeat(201)]) {
      expect(customModelId(bad)).toBeNull();
    }
  });
});

describe('customModels', () => {
  const ready = [provider('openai'), provider('openrouter')];

  it('offers the typed id for each provider that does not list it, the current one first', () => {
    expect(customModels('text-model', [], ready, 'openrouter').map((m) => m.provider)).toEqual(['openrouter', 'openai']);
    expect(customModels('text-model', [{ provider: 'openai', model: 'text-model' }], ready).map((m) => m.provider)).toEqual(['openrouter']);
    expect(customModels('text model', [], ready)).toEqual([]);
  });
});

describe('readyProviders', () => {
  const all = [provider('custom'), provider('ollama', false), provider('openai'), provider('openrouter'), provider('moonshot')];
  const ids = (keys: Parameters<typeof readyProviders>[1], settings = llm({})) => readyProviders(all, keys, settings).map((p) => p.id);

  it('keeps providers with a key, without need of one, or with an address, the default first', () => {
    expect(ids([])).toEqual(['ollama']);
    expect(ids([{ providerId: 'openrouter', hasKey: true }, { providerId: 'openai', hasKey: false }])).toEqual(['ollama', 'openrouter']);
    expect(ids([{ providerId: 'openai', hasKey: false, unreadable: true }])).toEqual(['ollama']);
    expect(ids([{ providerId: 'custom', hasKey: false, unreadable: true, apiBase: 'http://localhost:9000' }])).toEqual(['ollama']);
    expect(ids([{ providerId: 'moonshot', hasKey: false, unreadable: true }], llm({ apiKey: 'k' }))).toEqual(['ollama']);
    expect(ids([{ providerId: 'custom', hasKey: false, apiBase: 'http://localhost:9000' }])).toEqual(['custom', 'ollama']);
    expect(ids([], llm({ apiKey: 'k' }))).toEqual(['moonshot', 'ollama']);
  });
});
