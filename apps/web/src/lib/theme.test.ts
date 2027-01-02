import { afterEach, describe, expect, it, vi } from 'vitest';
import { applyStoredTheme, currentTheme, toggleTheme } from './theme';

const theme = () => document.documentElement.getAttribute('data-theme');

afterEach(() => {
  document.documentElement.removeAttribute('data-theme');
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('applyStoredTheme', () => {
  it('is dark when nothing or something else is stored', () => {
    applyStoredTheme();
    expect(theme()).toBe('dark');
    localStorage.setItem('rc-theme', 'blue');
    document.documentElement.setAttribute('data-theme', 'light');
    applyStoredTheme();
    expect(theme()).toBe('dark');
  });

  it('is light when light is stored', () => {
    localStorage.setItem('rc-theme', 'light');
    applyStoredTheme();
    expect(theme()).toBe('light');
  });

  it('is dark when the storage cannot be read', () => {
    localStorage.setItem('rc-theme', 'light');
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    applyStoredTheme();
    expect(theme()).toBe('dark');
  });
});

describe('toggleTheme', () => {
  it('switches, applies and stores the theme', () => {
    document.documentElement.setAttribute('data-theme', 'dark');
    expect(toggleTheme()).toBe('light');
    expect(theme()).toBe('light');
    expect(localStorage.getItem('rc-theme')).toBe('light');
    expect(toggleTheme()).toBe('dark');
    expect(theme()).toBe('dark');
    expect(localStorage.getItem('rc-theme')).toBe('dark');
  });
});

describe('currentTheme', () => {
  it('follows the system when no theme is set', () => {
    const matchMedia = vi.fn((query: string) => ({ matches: query === '(prefers-color-scheme: dark)' }));
    vi.stubGlobal('matchMedia', matchMedia);
    expect(currentTheme()).toBe('dark');
    matchMedia.mockReturnValue({ matches: false });
    expect(currentTheme()).toBe('light');
  });

  it('is light when the browser has no matchMedia', () => {
    vi.stubGlobal('matchMedia', undefined);
    expect(currentTheme()).toBe('light');
  });
});
