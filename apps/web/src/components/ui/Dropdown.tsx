import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/lib/cn';

const GAP = 4;
const PAD = 8;
const MAX_H = 288;

interface ListboxPos {
  left: number;
  width?: number;
  top?: number;
  bottom?: number;
  maxHeight: number;
}

export interface DropdownOption<T extends string> {
  value: T;
  label: ReactNode;
}

export function Select<T extends string>({
  value,
  options,
  onChange,
  placeholder = 'Select…',
  className,
  disabled = false,
  label,
}: {
  value: T | '';
  options: DropdownOption<T>[];
  onChange: (value: T) => void;
  placeholder?: ReactNode;
  className?: string;
  disabled?: boolean;
  label?: string;
}) {
  const current = options.find((o) => o.value === value);
  return (
    <Dropdown
      block
      disabled={disabled}
      value={current?.value}
      options={options}
      onChange={onChange}
      trigger={
        <span className={cn('selectn flex items-center text-left', className)}>
          {label ? (
            <>
              <span className="sr-only">{label}:</span>{' '}
            </>
          ) : null}
          <span className={cn('min-w-0 flex-1 truncate', current ? '' : 'text-faint')}>
            {current ? current.label : placeholder}
          </span>
        </span>
      }
    />
  );
}

function outOfView(el: HTMLElement): boolean {
  const r = el.getBoundingClientRect();
  if (r.bottom < 0 || r.top > window.innerHeight) return true;
  for (let box = el.parentElement; box; box = box.parentElement) {
    if (getComputedStyle(box).overflowY === 'visible') continue;
    const c = box.getBoundingClientRect();
    if (r.bottom < c.top || r.top > c.bottom) return true;
  }
  return false;
}

// Custom (non-native) dropdown matching the Steel theme.
export function Dropdown<T extends string>({
  value,
  options,
  onChange,
  trigger,
  align = 'left',
  width = 190,
  block = false,
  disabled = false,
  label,
  className,
}: {
  value?: T;
  options: DropdownOption<T>[];
  onChange: (value: T) => void;
  trigger: ReactNode;
  label?: string;
  align?: 'left' | 'right';
  width?: number;
  block?: boolean;
  disabled?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const lastOption = useRef<HTMLElement | null>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<ListboxPos | null>(null);

  const place = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const maxW = Math.max(0, window.innerWidth - PAD * 2);
    const resolvedWidth = block
      ? (r.width > 0 ? Math.min(r.width, maxW) : undefined)
      : Math.min(width, maxW);
    const span = resolvedWidth ?? 0;
    const rawLeft = !block && align === 'right' ? r.right - span : r.left;
    const left = Math.max(PAD, Math.min(rawLeft, window.innerWidth - span - PAD));
    const below = window.innerHeight - r.bottom - GAP - PAD;
    const above = r.top - GAP - PAD;
    if (below < Math.min(MAX_H, 200) && above > below) {
      setPos({
        left,
        width: resolvedWidth,
        bottom: window.innerHeight - r.top + GAP,
        maxHeight: above > 0 ? Math.min(MAX_H, above) : MAX_H,
      });
    } else {
      setPos({
        left,
        width: resolvedWidth,
        top: r.bottom + GAP,
        maxHeight: below > 0 ? Math.min(MAX_H, below) : MAX_H,
      });
    }
  }, [align, block, width]);

  useEffect(() => {
    if (disabled) {
      setOpen(false);
      return;
    }
    if (!open) return;
    place();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (ref.current?.contains(t) || popRef.current?.contains(t)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      triggerRef.current?.focus();
      setOpen(false);
    };
    const onScroll = (e: Event) => {
      if (e.target instanceof Node && popRef.current?.contains(e.target)) return;
      if (ref.current && outOfView(ref.current)) {
        if (popRef.current?.contains(document.activeElement)) triggerRef.current?.focus({ preventScroll: true });
        setOpen(false);
        return;
      }
      place();
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', place);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey, true);
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [open, disabled, place]);

  useEffect(() => {
    if (!open) return;
    const pop = popRef.current;
    const option = pop?.querySelector<HTMLElement>('[data-current]') ?? pop?.querySelector<HTMLElement>('button');
    option?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) {
      lastOption.current = null;
      return;
    }
    const active = document.activeElement;
    if (active && active !== document.body) return;
    if (!lastOption.current || lastOption.current.isConnected) return;
    lastOption.current = null;
    const option = popRef.current?.querySelector<HTMLElement>('button');
    if (option) {
      option.focus();
      return;
    }
    triggerRef.current?.focus();
    setOpen(false);
  }, [open, options]);

  const closeToTrigger = () => {
    triggerRef.current?.focus();
    setOpen(false);
  };

  const onListKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const stops = Array.from(e.currentTarget.querySelectorAll('button'));
    const i = stops.indexOf(e.target as HTMLButtonElement);
    if (e.key === 'Tab') {
      if (i !== (e.shiftKey ? 0 : stops.length - 1)) return;
      e.preventDefault();
      closeToTrigger();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      stops[(i + 1) % stops.length]?.focus();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      stops[(i - 1 + stops.length) % stops.length]?.focus();
    } else if (e.key === 'Home') {
      e.preventDefault();
      stops[0]?.focus();
    } else if (e.key === 'End') {
      e.preventDefault();
      stops[stops.length - 1]?.focus();
    }
  };

  return (
    <div ref={ref} className={cn('relative', block && 'w-full', className)}>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open && !disabled}
        aria-label={label}
        disabled={disabled}
        onClick={() => {
          if (!open) place();
          setOpen((o) => !o);
        }}
        className={cn('flex items-center', block && 'w-full', disabled && 'cursor-not-allowed opacity-50')}
      >
        {trigger}
      </button>
      {open && !disabled && pos
        ? createPortal(
            <div
              ref={popRef}
              role="listbox"
              data-popover=""
              onKeyDown={onListKey}
              onFocus={(e) => {
                lastOption.current = e.target as HTMLElement;
              }}
              style={{
                position: 'fixed',
                left: pos.left,
                width: pos.width,
                top: pos.top,
                bottom: pos.bottom,
                maxHeight: pos.maxHeight,
                zIndex: 100,
              }}
              className="overflow-auto rounded-[var(--radius)] border border-border2 bg-panel2 p-1 shadow-[var(--shadow)] phone:max-w-[calc(100vw-32px)]"
            >
              {options.map((o) => (
                <button
                  type="button"
                  role="option"
                  aria-selected={o.value === value}
                  key={o.value}
                  data-current={o.value === value ? '' : undefined}
                  onClick={() => {
                    closeToTrigger();
                    onChange(o.value);
                  }}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-[4px] px-2.5 py-1.5 text-left text-xs',
                    o.value === value ? 'bg-accent-dim text-accent-ink' : 'text-muted hover:bg-elev hover:text-text',
                  )}
                >
                  {o.label}
                </button>
              ))}
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
