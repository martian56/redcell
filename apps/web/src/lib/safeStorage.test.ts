import { afterEach, describe, expect, it, vi } from 'vitest';
import { safeStorage } from './safeStorage';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('safeStorage', () => {
  it('reads, writes and removes like the storage it wraps', () => {
    const s = safeStorage(() => sessionStorage);
    s.setItem('k', 'v');
    expect(s.getItem('k')).toBe('v');
    s.removeItem('k');
    expect(s.getItem('k')).toBeNull();
  });

  it('swallows write, read and remove failures', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('denied');
    });
    const s = safeStorage(() => localStorage);
    expect(() => s.setItem('k', 'v')).not.toThrow();
    expect(s.getItem('k')).toBeNull();
    expect(() => s.removeItem('k')).not.toThrow();
  });

  it('copes with storage that cannot be reached at all', () => {
    const s = safeStorage(() => {
      throw new Error('blocked');
    });
    expect(s.getItem('k')).toBeNull();
    expect(() => s.setItem('k', 'v')).not.toThrow();
  });
});
