import { create } from 'zustand';

const useLiveLink = create<{ down: Record<string, number> }>(() => ({ down: {} }));

export function trackLink(key: string, onBack: () => void) {
  let down = false;
  const set = (next: boolean) => {
    if (next === down) return;
    down = next;
    useLiveLink.setState((s) => ({ down: { ...s.down, [key]: (s.down[key] ?? 0) + (next ? 1 : -1) } }));
  };
  return {
    report: (up: boolean) => {
      set(!up);
      if (up) onBack();
    },
    release: () => set(false),
  };
}

export function useLinkDown(key: string): boolean {
  return useLiveLink((s) => (s.down[key] ?? 0) > 0);
}
