export const THINKING_VARIANTS = ['draw', 'patrol', 'breathe', 'turn', 'scan', 'lock'] as const;

export type ThinkingVariant = (typeof THINKING_VARIANTS)[number];

export function pickThinkingVariant(
  previous: ThinkingVariant | null,
  random: () => number = Math.random,
): ThinkingVariant {
  const choices = THINKING_VARIANTS.filter((variant) => variant !== previous);
  return choices[Math.floor(random() * choices.length)]!;
}
