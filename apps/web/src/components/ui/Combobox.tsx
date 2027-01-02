import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/lib/cn';
import { Icon } from './Icon';

// Searchable, paginated picker. The popover is portaled to the body with fixed
// positioning so it is never clipped by a scrolling or overflow-hidden ancestor.
export function Combobox<T>({
  items,
  current,
  getKey,
  getLabel,
  getSublabel,
  getMeta,
  onSelect,
  trigger,
  label,
  placeholder = 'Search…',
  pageSize = 6,
  width = 280,
  block = false,
  minWidth = 0,
  custom,
}: {
  items: T[];
  current?: T;
  getKey: (t: T) => string;
  getLabel: (t: T) => string;
  getSublabel?: (t: T) => string;
  getMeta?: (t: T) => string;
  onSelect: (t: T) => void;
  trigger: ReactNode;
  label?: string;
  placeholder?: string;
  pageSize?: number;
  width?: number;
  block?: boolean;
  minWidth?: number;
  custom?: { items: (text: string) => T[]; note: (t: T) => string };
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [page, setPage] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; width: number; top?: number; bottom?: number } | null>(null);

  const place = () => {
    const el = wrapRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const w = Math.min(Math.max(block ? r.width : width, minWidth), window.innerWidth - 16);
    const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
    const belowSpace = window.innerHeight - r.bottom;
    const needed = Math.max(300, (popRef.current?.offsetHeight ?? 0) + 12);
    if (belowSpace < needed && r.top > belowSpace) {
      setPos({ left, width: w, bottom: window.innerHeight - r.top + 4 });
    } else {
      setPos({ left, width: w, top: r.bottom + 4 });
    }
  };

  useEffect(() => {
    if (!open) return;
    place();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (wrapRef.current?.contains(t) || popRef.current?.contains(t)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      triggerRef.current?.focus();
      setOpen(false);
    };
    const reposition = () => place();
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('resize', reposition);
    window.addEventListener('scroll', reposition, true);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey, true);
      window.removeEventListener('resize', reposition);
      window.removeEventListener('scroll', reposition, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, block, width, minWidth]);

  useEffect(() => {
    setPage(0);
  }, [q]);

  const filtered = useMemo(
    () =>
      items.filter((i) =>
        `${getLabel(i)} ${getSublabel?.(i) ?? ''}`.toLowerCase().includes(q.toLowerCase()),
      ),
    [items, q, getLabel, getSublabel],
  );
  const typed = q.trim() && custom ? custom.items(q) : [];
  const rows = [...filtered.map((item) => ({ item, typed: false })), ...typed.map((item) => ({ item, typed: true }))];
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const clampPage = Math.min(page, pages - 1);
  const pageRows = rows.slice(clampPage * pageSize, clampPage * pageSize + pageSize);

  return (
    <div ref={wrapRef} className={cn('relative', block && 'w-full')}>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => {
          place();
          setOpen((o) => !o);
        }}
        className={cn('flex items-center', block && 'w-full')}
      >
        {label ? (
          <>
            <span className="sr-only">{label}:</span>{' '}
          </>
        ) : null}
        {trigger}
      </button>
      {open && pos
        ? createPortal(
            <div
              ref={popRef}
              data-popover
              style={{ position: 'fixed', left: pos.left, width: pos.width, top: pos.top, bottom: pos.bottom, zIndex: 100 }}
              className="rounded-[var(--radius)] border border-border2 bg-panel2 p-1.5 shadow-[var(--shadow)]"
            >
              <div className="mb-1 flex items-center gap-2 rounded-[var(--radius)] border border-border2 bg-bg px-2">
                <Icon name="search" size={13} className="text-faint" />
                <input
                  autoFocus
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder={placeholder}
                  className="h-8 flex-1 bg-transparent text-[13px] text-text outline-none placeholder:text-faint"
                />
              </div>
              <div className="max-h-64 overflow-auto">
                {pageRows.length === 0 ? (
                  <div className="px-2 py-3 text-center text-xs text-faint">No matches</div>
                ) : (
                  pageRows.map(({ item: i, typed: isTyped }) => {
                    const active = current && getKey(current) === getKey(i);
                    const meta = isTyped ? custom?.note(i) : getMeta?.(i);
                    return (
                      <button
                        type="button"
                        key={`${isTyped ? 'typed' : 'item'}:${getKey(i)}`}
                        onClick={() => {
                          onSelect(i);
                          setOpen(false);
                        }}
                        className={cn(
                          'flex w-full flex-col rounded-[4px] px-2.5 py-1.5 text-left phone:min-h-[var(--rc-tap-min)] phone:justify-center',
                          active ? 'bg-accent-dim' : 'hover:bg-elev',
                        )}
                      >
                        <span className={cn('text-xs', active ? 'text-accent-ink' : 'text-text')}>
                          {isTyped ? `Use "${getLabel(i)}"` : getLabel(i)}
                        </span>
                        {getSublabel || meta !== undefined ? (
                          <span className="flex flex-wrap justify-between gap-x-3 text-[10px] text-faint">
                            {getSublabel ? <span>{getSublabel(i)}</span> : null}
                            {meta !== undefined ? <span data-meta>{meta}</span> : null}
                          </span>
                        ) : null}
                      </button>
                    );
                  })
                )}
              </div>
              {pages > 1 ? (
                <div className="mt-1 flex items-center justify-between border-t border-border px-1 pt-1.5">
                  <button
                    type="button"
                    aria-label="Previous page"
                    disabled={clampPage === 0}
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                    className="grid h-6 w-6 place-items-center rounded text-faint hover:text-text disabled:opacity-40 phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)]"
                  >
                    <Icon name="chevronLeft" size={14} />
                  </button>
                  <span className="font-mono text-[10px] text-faint">
                    {clampPage + 1} / {pages}
                  </span>
                  <button
                    type="button"
                    aria-label="Next page"
                    disabled={clampPage >= pages - 1}
                    onClick={() => setPage((p) => Math.min(pages - 1, p + 1))}
                    className="grid h-6 w-6 place-items-center rounded text-faint hover:text-text disabled:opacity-40 phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)]"
                  >
                    <Icon name="chevronRight" size={14} />
                  </button>
                </div>
              ) : null}
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
