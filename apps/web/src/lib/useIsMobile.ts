import { useSyncExternalStore } from 'react';

export const MOBILE_MAX_WIDTH = 768;
export const PHONE_MAX_SHORT_SIDE = 540;
export const PHONE_CLASS = 'rc-phone';

const NARROW_QUERY = `(max-width: ${MOBILE_MAX_WIDTH}px)`;
const TOUCH_QUERY = '(hover: none) and (pointer: coarse)';

export type PhoneEnv = {
  narrow: boolean;
  touchOnly: boolean;
  screenWidth: number;
  screenHeight: number;
};

export function isPhone(env: PhoneEnv): boolean {
  if (env.narrow) return true;
  if (!env.touchOnly) return false;
  const short = Math.min(env.screenWidth || Infinity, env.screenHeight || Infinity);
  return short <= PHONE_MAX_SHORT_SIDE;
}

function query(q: string): MediaQueryList | null {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return null;
  return window.matchMedia(q);
}

export function readPhoneEnv(): PhoneEnv {
  const scr = typeof window !== 'undefined' ? window.screen : undefined;
  return {
    narrow: !!query(NARROW_QUERY)?.matches,
    touchOnly: !!query(TOUCH_QUERY)?.matches,
    screenWidth: scr?.width ?? 0,
    screenHeight: scr?.height ?? 0,
  };
}

export function detectPhone(): boolean {
  return isPhone(readPhoneEnv());
}

function subscribe(onChange: () => void): () => void {
  if (typeof window === 'undefined') return () => {};
  const lists = [query(NARROW_QUERY), query(TOUCH_QUERY)].filter((m): m is MediaQueryList => !!m);
  lists.forEach((m) => m.addEventListener?.('change', onChange));
  window.addEventListener('resize', onChange);
  window.addEventListener('orientationchange', onChange);
  return () => {
    lists.forEach((m) => m.removeEventListener?.('change', onChange));
    window.removeEventListener('resize', onChange);
    window.removeEventListener('orientationchange', onChange);
  };
}

export function watchPhoneClass(root: HTMLElement = document.documentElement): () => void {
  const apply = () => root.classList.toggle(PHONE_CLASS, detectPhone());
  apply();
  return subscribe(apply);
}

export function useIsMobile(): boolean {
  return useSyncExternalStore(subscribe, detectPhone, () => false);
}
