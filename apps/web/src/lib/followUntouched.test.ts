import { describe, expect, it } from 'vitest';
import { followUntouched } from './followUntouched';

type Choice = { provider?: string; model?: string; main?: boolean; mode?: string };
type Llm = Choice & { reasoningEffort: string; helpers: Record<string, Choice>; embedding: Choice };

const before: Llm = {
  provider: 'openai',
  model: 'gpt-a',
  reasoningEffort: 'medium',
  helpers: { summary: { provider: 'openai', model: 'gpt-a', main: false } },
  embedding: { mode: 'provider', provider: 'openai', model: 'embed-a' },
};

const elsewhere: Llm = {
  provider: 'anthropic',
  model: 'other',
  reasoningEffort: 'high',
  helpers: { summary: { provider: 'anthropic', model: 'other', main: false } },
  embedding: { mode: 'provider', provider: 'cohere', model: 'embed-c' },
};

describe('followUntouched', () => {
  it('keeps an edited default model with its own provider and still follows the other fields', () => {
    const merged = followUntouched(before, { ...before, model: 'gpt-b' }, elsewhere);
    expect(merged).toEqual({ ...elsewhere, provider: 'openai', model: 'gpt-b' });
  });

  it('keeps an edited helper model as one choice', () => {
    const picked = { provider: 'openai', model: 'gpt-b' };
    const merged = followUntouched(before, { ...before, helpers: { summary: picked } }, elsewhere);
    expect(merged).toEqual({ ...elsewhere, helpers: { summary: picked } });
  });

  it('does not mix a picked helper model with the main model chosen elsewhere', () => {
    const picked = { provider: 'openai', model: 'gpt-b' };
    const next = { ...before, helpers: { summary: { provider: '', model: '', main: true } } };
    const merged = followUntouched(before, { ...before, helpers: { summary: picked } }, next);
    expect(merged.helpers.summary).toEqual(picked);
  });

  it('keeps a helper switched from the main model to the same model picked by name', () => {
    const main: Llm = { ...before, helpers: { summary: { provider: 'openai', model: 'gpt-a', main: true } } };
    const picked = { provider: 'openai', model: 'gpt-a' };
    const merged = followUntouched(main, { ...main, helpers: { summary: picked } }, { ...main, reasoningEffort: 'high' });
    expect(merged.reasoningEffort).toBe('high');
    expect(merged.helpers.summary).toEqual(picked);
  });

  it('keeps an edited embedding model as one choice', () => {
    const local = { mode: 'local' };
    expect(followUntouched(before, { ...before, embedding: local }, elsewhere).embedding).toEqual(local);
    const model = { ...before.embedding, model: 'embed-b' };
    expect(followUntouched(before, { ...before, embedding: model }, elsewhere).embedding).toEqual(model);
  });

  it('takes the whole incoming choice when nothing was edited', () => {
    expect(followUntouched(before, structuredClone(before), elsewhere)).toEqual(elsewhere);
  });

  it('does not count fields the server fills in as edits', () => {
    const stored: Llm = { ...before, helpers: { summary: { provider: 'openai', model: 'gpt-b', main: false } } };
    const picked: Llm = { ...before, helpers: { summary: { provider: 'openai', model: 'gpt-b' } } };
    expect(followUntouched(before, picked, stored)).toEqual(stored);
    expect(followUntouched(stored, picked, elsewhere)).toEqual(elsewhere);
  });
});
