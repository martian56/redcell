import { describe, expect, it } from 'vitest';
import { contextText, costUnknown, formatContext, formatPrice, modelMetaText, priceText } from './modelMeta';

describe('model meta', () => {
  it('rounds prices per million tokens', () => {
    expect(formatPrice(0)).toBe('free');
    expect(formatPrice(0.004)).toBe('<$0.01');
    expect(formatPrice(0.1)).toBe('$0.10');
    expect(formatPrice(2.5)).toBe('$2.50');
    expect(formatPrice(15)).toBe('$15');
    expect(formatPrice(12.25)).toBe('$12.3');
  });

  it('shortens context windows', () => {
    expect(formatContext(128000)).toBe('128K');
    expect(formatContext(131072)).toBe('128K');
    expect(formatContext(1048576)).toBe('1M');
    expect(formatContext(1000000)).toBe('1M');
    expect(formatContext(400000)).toBe('400K');
    expect(formatContext(2097152)).toBe('2M');
    expect(formatContext(512)).toBe('512');
  });

  it('builds the line and says plainly what is unknown', () => {
    expect(modelMetaText({ inputPrice: 0.1, outputPrice: 0.5, context: 1048576 })).toBe('$0.10 in, $0.50 out, 1M context');
    expect(modelMetaText({ inputPrice: 0, outputPrice: 0, context: 32768 })).toBe('free, 32K context');
    expect(modelMetaText({ inputPrice: null, outputPrice: null, context: null })).toBe('price unknown, context unknown');
    expect(modelMetaText(undefined)).toBe('price unknown, context unknown');
    expect(modelMetaText(null)).toBe('Not in the catalog. Price and context size are unknown.');
    expect(priceText({ inputPrice: null, outputPrice: null, priceNote: '$0.006 per minute' })).toBe('$0.006 per minute');
    expect(contextText({ inputPrice: null, outputPrice: null, priceNote: '$0.006 per minute', context: null })).toBeNull();
  });
});

describe('costUnknown', () => {
  const priced = { inputPrice: 1, outputPrice: 2, context: 1000 };

  it('is unknown only when tokens were used, nothing was charged and there is no price', () => {
    expect(costUnknown(0, 500, null)).toBe(true);
    expect(costUnknown(0, 500, { ...priced, inputPrice: null })).toBe(true);
    expect(costUnknown(0.2, 500, null)).toBe(false);
    expect(costUnknown(0, 0, null)).toBe(false);
    expect(costUnknown(0, 500, priced)).toBe(false);
    expect(costUnknown(0, 500, undefined)).toBe(false);
    expect(costUnknown(0, 500, null, 'ollama')).toBe(false);
  });
});
