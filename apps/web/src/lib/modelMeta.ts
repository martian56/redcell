import type { AvailableModel } from '@redcell/api-client';

export type ModelFacts = Pick<AvailableModel, 'inputPrice' | 'outputPrice' | 'priceNote' | 'context'>;

export function formatPrice(value: number): string {
  if (value === 0) return 'free';
  if (value < 0.01) return '<$0.01';
  if (value < 10) return `$${value.toFixed(2)}`;
  const rounded = Math.round(value * 10) / 10;
  return `$${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}`;
}

export function formatContext(tokens: number): string {
  const kilo = tokens % 1000 !== 0 && tokens % 1024 === 0 ? 1024 : 1000;
  const short = (n: number) => {
    const r = Math.round(n * 10) / 10;
    return Number.isInteger(r) ? `${r}` : r.toFixed(1);
  };
  if (tokens >= kilo * kilo) return `${short(tokens / (kilo * kilo))}M`;
  if (tokens >= kilo) return `${Math.round(tokens / kilo)}K`;
  return `${tokens}`;
}

export function priceText(m: ModelFacts | null | undefined): string {
  if (m?.inputPrice == null || m.outputPrice == null) return m?.priceNote ?? 'price unknown';
  if (m.inputPrice === 0 && m.outputPrice === 0) return 'free';
  return `${formatPrice(m.inputPrice)} in, ${formatPrice(m.outputPrice)} out`;
}

export function contextText(m: ModelFacts | null | undefined): string | null {
  if (m?.priceNote && m.inputPrice == null && m.context == null) return null;
  return m?.context ? `${formatContext(m.context)} context` : 'context unknown';
}

export function modelMetaText(m: ModelFacts | null | undefined): string {
  return [priceText(m), contextText(m)].filter(Boolean).join(', ');
}
