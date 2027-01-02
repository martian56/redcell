import { useEffect, useState, type KeyboardEvent } from 'react';
import { create } from 'zustand';
import { cn } from '@/lib/cn';
import { Icon } from '@/components/ui/Icon';

export type Tone = 'default' | 'success' | 'error' | 'warning' | 'critical' | 'info';

interface ToastItem {
  id: number;
  title: string;
  body?: string;
  tone: Tone;
  ttl: number;
  onClick?: () => void;
}

interface RichToast {
  title: string;
  body?: string;
  tone?: Tone;
  /** ms before auto-dismiss, paused while the toast is hovered or has focus; 0 keeps it until clicked/dismissed. */
  durationMs?: number;
  onClick?: () => void;
}

interface ToastState {
  toasts: ToastItem[];
  push: (msg: string, tone?: Tone) => void;
  pushRich: (t: RichToast) => void;
  dismiss: (id: number) => void;
}

let seq = 1;

export const useToasts = create<ToastState>((set) => ({
  toasts: [],
  push: (msg, tone = 'default') => useToasts.getState().pushRich({ title: msg, tone }),
  pushRich: ({ title, body, tone = 'default', durationMs, onClick }) => {
    const id = seq++;
    const ttl = durationMs ?? (tone === 'critical' ? 10000 : tone === 'error' || tone === 'warning' ? 6000 : 4000);
    set((s) => {
      let next = [...s.toasts, { id, title, body, tone, ttl, onClick }];
      if (next.length > 5) next = next.slice(-5);
      return { toasts: next };
    });
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

/** One-line toast helper (back-compat). */
export const toast = (msg: string, tone?: Tone) => useToasts.getState().push(msg, tone);
/** Rich toast: title + body, tone, click action, optional persistence. */
export const notifyToast = (t: RichToast) => useToasts.getState().pushRich(t);

// Dev-only: expose a toast trigger on window for manual/automated QA.
if (typeof window !== 'undefined' && import.meta.env.DEV) {
  (window as unknown as { __toast?: typeof notifyToast }).__toast = notifyToast;
}

const TONE_ACCENT: Record<Tone, string> = {
  default: 'var(--color-border2)',
  info: 'var(--color-info)',
  success: 'var(--color-live)',
  warning: 'var(--color-med)',
  error: 'var(--crit)',
  critical: 'var(--crit)',
};

const TONE_TEXT: Record<Tone, string> = {
  default: 'text-text',
  info: 'text-faint',
  success: 'text-live',
  warning: 'text-med',
  error: 'text-crit',
  critical: 'text-crit',
};

function ToastCard({ t }: { t: ToastItem }) {
  const dismiss = useToasts((s) => s.dismiss);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const paused = hovered || focused;
  useEffect(() => {
    if (t.ttl <= 0 || paused) return;
    const timer = setTimeout(() => dismiss(t.id), t.ttl);
    return () => clearTimeout(timer);
  }, [t.id, t.ttl, paused, dismiss]);

  const clickable = !!t.onClick;
  const act = () => {
    t.onClick?.();
    dismiss(t.id);
  };
  return (
    <div
      role="status"
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={{ borderLeftColor: TONE_ACCENT[t.tone] }}
      className="toast-in pointer-events-auto relative flex w-full items-start gap-2 rounded-[var(--radius)] border border-border2 border-l-2 bg-panel2 py-2.5 pl-3.5 pr-8 text-left shadow-[var(--shadow)]"
    >
      <div
        className={cn('min-w-0 flex-1', clickable && 'cursor-pointer')}
        {...(clickable
          ? {
              role: 'button',
              tabIndex: 0,
              onClick: act,
              onKeyDown: (e: KeyboardEvent) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  act();
                }
              },
            }
          : {})}
      >
        <div className={cn('text-xs font-semibold', TONE_TEXT[t.tone])}>{t.title}</div>
        {t.body ? <div className="mt-0.5 text-[11px] leading-snug text-muted">{t.body}</div> : null}
      </div>
      <button
        type="button"
        aria-label="Dismiss notification"
        onClick={() => dismiss(t.id)}
        className="absolute right-1.5 top-1.5 grid h-5 w-5 place-items-center rounded text-muted transition-colors hover:bg-[var(--color-border2)] hover:text-text"
      >
        <Icon name="close" size={10} />
      </button>
    </div>
  );
}

export function Toaster() {
  const toasts = useToasts((s) => s.toasts);
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[100] phone:bottom-[calc(var(--rc-bottom-nav-h)+var(--rc-safe-bottom)+12px)] phone:max-h-[calc(100dvh-var(--rc-bottom-nav-h)-var(--rc-safe-bottom)-24px)] phone:justify-end phone:overflow-hidden flex w-[320px] max-w-[92vw] flex-col gap-2">
      {toasts.map((t) => (
        <ToastCard key={t.id} t={t} />
      ))}
    </div>
  );
}
