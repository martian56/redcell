import { describe, expect, it } from 'vitest';
import { phaseLabel } from './phases';

describe('phaseLabel', () => {
  it('names the phases of a code review for reading code', () => {
    expect(phaseLabel('Reconnaissance', 'code')).toBe('Mapping');
    expect(phaseLabel('Exploitation', 'code')).toBe('Review');
    expect(phaseLabel('Post-Exploitation', 'code')).toBe('Review');
    expect(phaseLabel('Reporting', 'code')).toBe('Reporting');
  });

  it('keeps the stored name for every other session type', () => {
    for (const kind of ['network', 'general', 'mobile', 'osint', undefined]) {
      expect(phaseLabel('Reconnaissance', kind)).toBe('Reconnaissance');
      expect(phaseLabel('Exploitation', kind)).toBe('Exploitation');
    }
  });
});
