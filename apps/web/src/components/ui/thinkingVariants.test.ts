import { describe, expect, it } from 'vitest';
import { THINKING_VARIANTS, pickThinkingVariant, type ThinkingVariant } from './thinkingVariants';

function seeded(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state * 16807) % 2147483647;
    return (state - 1) / 2147483646;
  };
}

describe('pickThinkingVariant', () => {
  it.each(THINKING_VARIANTS)('never repeats %s right after it was shown', (previous) => {
    const random = seeded(7);
    for (let i = 0; i < 200; i += 1) {
      expect(pickThinkingVariant(previous, random)).not.toBe(previous);
    }
  });

  it('shows all six over many draws', () => {
    const random = seeded(42);
    const seen = new Set<ThinkingVariant>();
    let previous: ThinkingVariant | null = null;
    for (let i = 0; i < 300; i += 1) {
      previous = pickThinkingVariant(previous, random);
      seen.add(previous);
    }
    expect(THINKING_VARIANTS).toHaveLength(6);
    expect([...seen].sort()).toEqual([...THINKING_VARIANTS].sort());
  });

  it('can start on any of the six', () => {
    const first = THINKING_VARIANTS.map((_, i) => pickThinkingVariant(null, () => i / THINKING_VARIANTS.length));
    expect(first).toEqual([...THINKING_VARIANTS]);
  });
});
