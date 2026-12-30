import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { createPortal } from 'react-dom';
import { Icon } from './Icon';

const FOCUSABLE =
  'a[href], button:enabled, input:enabled, select:enabled, textarea:enabled, summary, [tabindex], [contenteditable="true"]';

function tabStops(panel: HTMLElement): HTMLElement[] {
  return [...panel.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
    (el) => el.tabIndex >= 0 && getComputedStyle(el).display !== 'none',
  );
}

export function keepTabInside(e: ReactKeyboardEvent<HTMLElement>) {
  const from = e.target as HTMLElement;
  if (e.key !== 'Tab' || e.defaultPrevented) return;
  const area = e.currentTarget.contains(from) ? e.currentTarget : from.closest<HTMLElement>('[data-popover]');
  if (!area) return;
  const stops = tabStops(area);
  const first = stops[0];
  const last = stops[stops.length - 1];
  const leaving = e.shiftKey ? from === first || from === area : from === last;
  if (!leaving) return;
  e.preventDefault();
  (e.shiftKey ? last : first)?.focus();
}

export function useRestoreFocusOnClose(panelRef: RefObject<HTMLElement | null>) {
  const [focusedAtOpen] = useState(() => document.activeElement);

  useEffect(() => {
    const panel = panelRef.current;
    if (!panel) return;
    const active = document.activeElement;
    const opener = active === document.body || panel.contains(active) ? focusedAtOpen : active;
    return () => {
      if (panel.isConnected || document.activeElement !== document.body) return;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [focusedAtOpen, panelRef]);
}

interface PanelProps {
  onClose: () => void;
  title: string;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
}

export function Dialog({ open, ...panel }: PanelProps & { open: boolean }) {
  return open ? <DialogPanel {...panel} /> : null;
}

function DialogPanel({ onClose, title, children, footer, width = 460 }: PanelProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  useRestoreFocusOnClose(panelRef);

  useEffect(() => {
    const body = bodyRef.current;
    if (!body || body.contains(document.activeElement)) return;
    const field = body.querySelector<HTMLElement>('input:not([disabled]), textarea:not([disabled])');
    if (field) field.focus();
    else if (!panelRef.current?.contains(document.activeElement)) panelRef.current?.focus();
  }, []);

  const titleId = useId();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  return createPortal(
    <div
      className="rc-modal fixed inset-0 z-[90] grid place-items-center bg-[var(--overlay)] p-4"
      onMouseDown={onClose}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="rc-modal-panel w-full outline-none overflow-hidden rounded-[var(--radius)] border border-border2 bg-panel shadow-[var(--shadow)]"
        style={{ maxWidth: width }}
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={keepTabInside}
      >
        <div className="rc-modal-head flex items-center gap-2 border-b border-border px-4 py-3">
          <h2 id={titleId} className="min-w-0 truncate text-sm font-bold">{title}</h2>
          <button type="button" className="-my-3 -mr-3 ml-auto shrink-0 p-3 text-faint -outline-offset-2 hover:text-text" onClick={onClose} aria-label="Close">
            <Icon name="close" size={16} />
          </button>
        </div>
        <div ref={bodyRef} className="rc-modal-body p-4">
          {children}
        </div>
        {footer ? (
          <div className="rc-modal-foot flex justify-end gap-2 border-t border-border px-4 py-3">{footer}</div>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}
