import { describe, expect, it } from 'vitest';
import type { AvailableModel, CreateRunInput, Run } from '@redcell/api-client';
import { initialRunModel, latestRun } from './runModel';

const model = (provider: string, name: string) =>
  ({ provider, providerLabel: provider, model: name, inputPrice: null, outputPrice: null, context: null }) as AvailableModel;

const models = [
  model('meta', 'meta/muse-ember'),
  model('openrouter', 'deepseek/deepseek-v4.1-flash-1214:tee'),
  model('openai', 'gpt-5'),
  model('azure', 'gpt-5'),
];

const run = (id: string, startedAt: string, m: string, provider?: string) =>
  ({ id, sessionId: 's', name: id, status: 'completed', phase: 'Reporting', startedAt, elapsedSec: 0, tokens: 0, costUsd: 0, model: m, provider }) as Run;

const defaults = { provider: 'meta', model: 'meta/muse-ember' };

describe('initialRunModel', () => {
  it('prefers the session model over the settings default', () => {
    const session = { provider: 'openrouter', model: 'deepseek/deepseek-v4.1-flash-1214:tee' };
    expect(initialRunModel(models, session, [run('r1', '2026-12-01', 'gpt-5', 'openai')], defaults)).toBe(models[1]);
  });

  it('falls back to the latest run of the session when the session has no model', () => {
    const runs = [run('old', '2026-12-01T00:00:00Z', 'meta/muse-ember', 'meta'), run('new', '2026-12-02T00:00:00Z', 'gpt-5', 'azure')];
    expect(initialRunModel(models, { provider: undefined, model: undefined }, runs, defaults)).toBe(models[3]);
    expect(latestRun(runs)?.id).toBe('new');
  });

  it('uses the settings default when neither the session nor its runs name a model', () => {
    expect(initialRunModel(models, {}, [], defaults)).toBe(models[0]);
    expect(initialRunModel(models, undefined, undefined, { provider: 'openai', model: 'gpt-5' })).toBe(models[2]);
  });

  it('skips a session model that is not available and keeps going down the order', () => {
    const runs = [run('r1', '2026-12-01', 'gpt-5', 'openai')];
    expect(initialRunModel(models, { provider: 'x', model: 'gone' }, runs, defaults)).toBe(models[2]);
    expect(initialRunModel(models, { provider: 'x', model: 'gone' }, [], { model: 'gone too' })).toBe(models[0]);
    expect(initialRunModel([], undefined, undefined, undefined)).toBeNull();
  });

  it('keeps a model that is not listed when its provider is set up', () => {
    const ready = [{ id: 'openai', label: 'OpenAI' }];
    const picked = initialRunModel(models, { provider: 'openai', model: 'text-model' }, [], defaults, ready);
    expect(picked).toMatchObject({ provider: 'openai', providerLabel: 'OpenAI', model: 'text-model', inputPrice: null, context: null });
    expect(initialRunModel(models, {}, [], { provider: 'openai', model: 'text-model' }, ready)?.model).toBe('text-model');
  });

  it('matches by model alone when the provider differs', () => {
    expect(initialRunModel(models, { provider: 'other', model: 'deepseek/deepseek-v4.1-flash-1214:tee' }, [], defaults)).toBe(models[1]);
  });
});

describe('CreateRunInput', () => {
  it('lets a caller leave the model to the server', () => {
    const input: CreateRunInput = { name: 'assess' };
    expect(input.model).toBeUndefined();
  });
});
