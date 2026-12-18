import { describe, expect, it } from 'vitest';
import { isImageType } from './ChatPanel';

describe('isImageType', () => {
  it('is true for image content types', () => {
    expect(isImageType('image/png')).toBe(true);
    expect(isImageType('image/jpeg')).toBe(true);
  });

  it('is false for non-image content types', () => {
    expect(isImageType('application/pdf')).toBe(false);
    expect(isImageType('text/plain')).toBe(false);
  });

  it('does not throw when the content type is missing (issue #320)', () => {
    expect(isImageType(undefined)).toBe(false);
    expect(isImageType('')).toBe(false);
  });
});
