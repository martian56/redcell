import { create } from 'zustand';

const useLiveLink = create<{ down: Record<string, number> }>(() => ({ down: {} }));

const MAX_WAIT = 30_000;

export function trackLink(key: string, recover: () => Promise<unknown>) {
  let down = false;
  let behind = false;
  let attempt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const stop = () => {
    attempt += 1;
    clearTimeout(timer);
  };
  const load = (wait: number) => {
    const mine = ++attempt;
    recover().then(
      () => {
        if (attempt === mine) behind = false;
      },
      () => {
        if (attempt === mine) timer = setTimeout(() => load(Math.min(wait * 2, MAX_WAIT)), wait);
      },
    );
  };
  const set = (next: boolean) => {
    if (next === down) return;
    down = next;
    useLiveLink.setState((s) => ({ down: { ...s.down, [key]: (s.down[key] ?? 0) + (next ? 1 : -1) } }));
  };
  return {
    report: (up: boolean) => {
      stop();
      set(!up);
      behind = true;
      if (up) load(1000);
    },
    catchUp: () => {
      behind = true;
      load(1000);
    },
    release: () => {
      stop();
      set(false);
      return behind;
    },
  };
}

export function useLinkDown(key: string): boolean {
  return useLiveLink((s) => (s.down[key] ?? 0) > 0);
}
