import { describe, expect, it } from 'vitest';
import { compareVersions, plainVersion } from './versions';

describe('versions', () => {
  it('strips the v prefix', () => {
    expect(plainVersion('v0.19.2')).toBe('0.19.2');
    expect(plainVersion('0.19.2')).toBe('0.19.2');
  });

  it('compares numerically', () => {
    expect(compareVersions('v0.10.0', '0.9.9')).toBe(1);
    expect(compareVersions('0.19.2', 'v0.19.2')).toBe(0);
    expect(compareVersions('0.19.1', '0.19.2')).toBe(-1);
    expect(compareVersions('1.0', '1.0.0')).toBe(0);
  });
});
