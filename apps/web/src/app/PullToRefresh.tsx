import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useIsMobile } from '@/lib/useIsMobile';
import { refreshApp } from '@/lib/refreshApp';

const THRESHOLD = 70;
const MAX = 110;
const DAMP = 0.5;
const OVERLAY_SELECTOR =
  '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], [aria-modal="true"], [data-popover], .rc-modal, .overlay, .mdrawer-backdrop, .menu';

function targetElement(target: EventTarget | null): Element | null {
  if (target instanceof Element) return target;
  if (target instanceof Node) return target.parentElement;
  return null;
}

function insideOverlay(target: Element | null): boolean {
  return !!target?.closest(OVERLAY_SELECTOR);
}

function hasScrolledAncestor(target: Element | null, boundary: HTMLElement): boolean {
  let node = target;
  while (node && node !== boundary) {
    if (node instanceof HTMLElement && node.scrollTop > 0) return true;
    node = node.parentElement;
  }
  return false;
}

export function PullToRefresh({ className, children }: { className?: string; children: ReactNode }) {
  const isMobile = useIsMobile();
  const ref = useRef<HTMLDivElement>(null);
  const startY = useRef<number | null>(null);
  const pullRef = useRef(0);
  const refreshingRef = useRef(false);
  const [pull, setPull] = useState(0);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || !isMobile) return;

    const setDist = (v: number) => {
      pullRef.current = v;
      setPull(v);
    };

    const onStart = (e: TouchEvent) => {
      const t = e.touches[0];
      const target = targetElement(e.target);
      if (
        !t ||
        el.scrollTop > 0 ||
        refreshingRef.current ||
        insideOverlay(target) ||
        hasScrolledAncestor(target, el)
      ) {
        startY.current = null;
        if (!refreshingRef.current) setDist(0);
        return;
      }
      startY.current = t.clientY;
    };
    const onMove = (e: TouchEvent) => {
      const t = e.touches[0];
      if (startY.current === null || !t) return;
      if (el.scrollTop > 0 || hasScrolledAncestor(targetElement(e.target), el)) {
        startY.current = null;
        setDist(0);
        return;
      }
      const dy = t.clientY - startY.current;
      if (dy <= 0) {
        setDist(0);
        return;
      }
      const dist = Math.min(MAX, dy * DAMP);
      setDist(dist);
      if (dist > 4) e.preventDefault();
    };
    const onEnd = () => {
      if (startY.current === null) return;
      startY.current = null;
      if (pullRef.current < THRESHOLD) {
        setDist(0);
        return;
      }
      refreshingRef.current = true;
      setRefreshing(true);
      setDist(THRESHOLD);
      void refreshApp();
    };
    const onCancel = () => {
      startY.current = null;
      setDist(0);
    };

    el.addEventListener('touchstart', onStart, { passive: true });
    el.addEventListener('touchmove', onMove, { passive: false });
    el.addEventListener('touchend', onEnd);
    el.addEventListener('touchcancel', onCancel);
    return () => {
      el.removeEventListener('touchstart', onStart);
      el.removeEventListener('touchmove', onMove);
      el.removeEventListener('touchend', onEnd);
      el.removeEventListener('touchcancel', onCancel);
    };
  }, [isMobile]);

  return (
    <div ref={ref} className={className}>
      <div className="ptr" style={{ height: pull, opacity: pull > 8 ? 1 : 0 }}>
        <span
          className={`ptr-spin${refreshing ? ' on' : ''}`}
          style={refreshing ? undefined : { transform: `rotate(${Math.round(pull * 2.6)}deg)` }}
        />
      </div>
      {children}
    </div>
  );
}
