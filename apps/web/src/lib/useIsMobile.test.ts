import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { isPhone, PHONE_CLASS, useIsMobile, watchPhoneClass } from './useIsMobile';

type Listener = () => void;

function installEnv(initial: { narrow: boolean; touchOnly: boolean; screen: [number, number] }) {
  const state = { ...initial };
  const listeners = new Set<Listener>();
  window.matchMedia = vi.fn((q: string) => ({
    get matches() {
      return q.includes('max-width') ? state.narrow : state.touchOnly;
    },
    media: q,
    onchange: null,
    addEventListener: (_type: string, cb: Listener) => listeners.add(cb),
    removeEventListener: (_type: string, cb: Listener) => listeners.delete(cb),
    addListener: (cb: Listener) => listeners.add(cb),
    removeListener: (cb: Listener) => listeners.delete(cb),
    dispatchEvent: () => true,
  })) as unknown as typeof window.matchMedia;
  const setScreen = ([w, h]: [number, number]) => {
    vi.spyOn(window.screen, 'width', 'get').mockReturnValue(w);
    vi.spyOn(window.screen, 'height', 'get').mockReturnValue(h);
  };
  setScreen(state.screen);
  return {
    rotate(next: { narrow: boolean; screen: [number, number] }) {
      state.narrow = next.narrow;
      setScreen(next.screen);
      listeners.forEach((cb) => cb());
      window.dispatchEvent(new Event('resize'));
    },
    listenerCount: () => listeners.size,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
  document.documentElement.classList.remove(PHONE_CLASS);
});

describe('isPhone', () => {
  const base = { narrow: false, touchOnly: false, screenWidth: 1440, screenHeight: 900 };

  it('treats any narrow viewport as a phone, as before', () => {
    expect(isPhone({ ...base, narrow: true })).toBe(true);
  });

  it('keeps a touch phone on the phone layout in landscape', () => {
    expect(isPhone({ narrow: false, touchOnly: true, screenWidth: 844, screenHeight: 390 })).toBe(true);
    expect(isPhone({ narrow: false, touchOnly: true, screenWidth: 390, screenHeight: 844 })).toBe(true);
  });

  it('leaves tablets on the desktop layout when wide', () => {
    expect(isPhone({ narrow: false, touchOnly: true, screenWidth: 1024, screenHeight: 768 })).toBe(false);
    expect(isPhone({ narrow: false, touchOnly: true, screenWidth: 1180, screenHeight: 820 })).toBe(false);
  });

  it('leaves a short desktop window with a mouse on the desktop layout', () => {
    expect(isPhone({ narrow: false, touchOnly: false, screenWidth: 1280, screenHeight: 480 })).toBe(false);
  });

  it('does not call a touch device a phone when its screen size is unknown', () => {
    expect(isPhone({ narrow: false, touchOnly: true, screenWidth: 0, screenHeight: 0 })).toBe(false);
  });
});

describe('useIsMobile', () => {
  it('stays true when a phone turns sideways', () => {
    const env = installEnv({ narrow: true, touchOnly: true, screen: [390, 844] });
    const { result } = renderHook(() => useIsMobile());
    expect(result.current).toBe(true);
    act(() => env.rotate({ narrow: false, screen: [844, 390] }));
    expect(result.current).toBe(true);
  });

  it('is false on a desktop and follows a window shrinking below the breakpoint', () => {
    const env = installEnv({ narrow: false, touchOnly: false, screen: [1920, 1080] });
    const { result } = renderHook(() => useIsMobile());
    expect(result.current).toBe(false);
    act(() => env.rotate({ narrow: true, screen: [1920, 1080] }));
    expect(result.current).toBe(true);
  });

  it('detaches its listeners on unmount', () => {
    const env = installEnv({ narrow: true, touchOnly: false, screen: [390, 844] });
    const { unmount } = renderHook(() => useIsMobile());
    expect(env.listenerCount()).toBeGreaterThan(0);
    unmount();
    expect(env.listenerCount()).toBe(0);
  });
});

describe('watchPhoneClass', () => {
  it('puts the phone class on the root and keeps it in landscape', () => {
    const env = installEnv({ narrow: true, touchOnly: true, screen: [390, 844] });
    const stop = watchPhoneClass();
    expect(document.documentElement.classList.contains(PHONE_CLASS)).toBe(true);
    env.rotate({ narrow: false, screen: [844, 390] });
    expect(document.documentElement.classList.contains(PHONE_CLASS)).toBe(true);
    stop();
  });

  it('removes the class when a desktop window grows past the breakpoint', () => {
    const env = installEnv({ narrow: true, touchOnly: false, screen: [1920, 1080] });
    const stop = watchPhoneClass();
    expect(document.documentElement.classList.contains(PHONE_CLASS)).toBe(true);
    env.rotate({ narrow: false, screen: [1920, 1080] });
    expect(document.documentElement.classList.contains(PHONE_CLASS)).toBe(false);
    stop();
  });
});
