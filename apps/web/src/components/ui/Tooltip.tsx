import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

interface TipState {
  text: string;
  x: number;
  y: number;
  place: 'top' | 'bottom';
}

interface MouseEventWithCapabilities extends MouseEvent {
  sourceCapabilities?: {
    firesTouchEvents?: boolean;
  } | null;
}

const EDGE = 8;
const TOUCH_MOUSE_IGNORE_MS = 1000;
const POINTER_FOCUS_IGNORE_MS = 500;

function matchesFocusVisible(node: EventTarget | null): boolean {
  if (!(node instanceof Element)) return false;
  try {
    return node.matches(':focus-visible');
  } catch {
    return true;
  }
}

export function tipLeft(x: number, width: number, viewport: number): number {
  const half = width / 2;
  if (width + EDGE * 2 >= viewport) return viewport / 2;
  return Math.min(Math.max(x, EDGE + half), viewport - EDGE - half);
}

export function TooltipLayer() {
  const [tip, setTip] = useState<TipState | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const currentRef = useRef<Element | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let lastTouchAt = -Infinity;
    let lastPointerDownAt = -Infinity;
    let pressedEl: Element | null = null;

    const clearTimer = () => {
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
    const hide = () => {
      clearTimer();
      currentRef.current = null;
      setTip(null);
    };
    const show = (el: Element, delay: number) => {
      const text = el.getAttribute('data-tip');
      if (!text) return;
      currentRef.current = el;
      clearTimer();
      timerRef.current = setTimeout(() => {
        if (currentRef.current !== el || !el.isConnected) return;
        const r = el.getBoundingClientRect();
        const place: TipState['place'] = r.top < 56 ? 'bottom' : 'top';
        setTip({
          text,
          x: Math.round(r.left + r.width / 2),
          y: Math.round(place === 'top' ? r.top : r.bottom),
          place,
        });
      }, delay);
    };
    const target = (e: Event) => (e.target instanceof Element ? e.target.closest('[data-tip]') : null);
    const isFromTouch = (e: MouseEvent) =>
      Boolean((e as MouseEventWithCapabilities).sourceCapabilities?.firesTouchEvents) ||
      Date.now() - lastTouchAt < TOUCH_MOUSE_IGNORE_MS;

    const onPointerOver = (e: PointerEvent) => {
      if (e.pointerType === 'touch') {
        lastTouchAt = Date.now();
      } else if (e.pointerType === 'mouse') {
        lastTouchAt = -Infinity;
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      const now = Date.now();
      lastPointerDownAt = now;
      if (e.pointerType === 'touch') {
        lastTouchAt = now;
      }
      pressedEl = target(e);
      hide();
    };
    const onPointerUp = (e: PointerEvent) => {
      if (e.pointerType === 'touch') {
        lastTouchAt = Date.now();
      }
    };
    const onMouseDown = (e: MouseEvent) => {
      lastPointerDownAt = Date.now();
      pressedEl = target(e);
      hide();
    };
    const onTouchStart = (e: TouchEvent) => {
      const now = Date.now();
      lastTouchAt = now;
      lastPointerDownAt = now;
      pressedEl = target(e);
      hide();
    };
    const onTouchEnd = () => {
      lastTouchAt = Date.now();
    };
    const onOver = (e: MouseEvent) => {
      if (isFromTouch(e)) return;
      const el = target(e);
      if (el) {
        if (el === pressedEl) return;
        pressedEl = null;
        if (el !== currentRef.current) show(el, 400);
      } else {
        pressedEl = null;
        if (currentRef.current) hide();
      }
    };
    const onOut = (e: MouseEvent) => {
      if (!pressedEl) return;
      if (!(e.target instanceof Node) || !pressedEl.contains(e.target)) return;
      if (e.relatedTarget instanceof Node && pressedEl.contains(e.relatedTarget)) return;
      pressedEl = null;
    };
    const onFocusIn = (e: FocusEvent) => {
      const now = Date.now();
      if (now - lastPointerDownAt < POINTER_FOCUS_IGNORE_MS || now - lastTouchAt < TOUCH_MOUSE_IGNORE_MS) {
        return;
      }
      if (!matchesFocusVisible(e.target)) return;
      const el = target(e);
      if (el) {
        pressedEl = null;
        show(el, 0);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        hide();
        return;
      }
      if (!e.metaKey && !e.ctrlKey && !e.altKey) {
        lastPointerDownAt = -Infinity;
        lastTouchAt = -Infinity;
        pressedEl = null;
      }
    };

    document.addEventListener('pointerover', onPointerOver, true);
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('pointerup', onPointerUp, true);
    document.addEventListener('mousedown', onMouseDown, true);
    document.addEventListener('touchstart', onTouchStart, { capture: true, passive: true });
    document.addEventListener('touchend', onTouchEnd, { capture: true, passive: true });
    document.addEventListener('touchcancel', onTouchEnd, { capture: true, passive: true });
    document.addEventListener('mouseover', onOver, true);
    document.addEventListener('mouseout', onOut, true);
    document.addEventListener('focusin', onFocusIn, true);
    document.addEventListener('focusout', hide, true);
    window.addEventListener('scroll', hide, true);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      clearTimer();
      document.removeEventListener('pointerover', onPointerOver, true);
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('pointerup', onPointerUp, true);
      document.removeEventListener('mousedown', onMouseDown, true);
      document.removeEventListener('touchstart', onTouchStart, true);
      document.removeEventListener('touchend', onTouchEnd, true);
      document.removeEventListener('touchcancel', onTouchEnd, true);
      document.removeEventListener('mouseover', onOver, true);
      document.removeEventListener('mouseout', onOut, true);
      document.removeEventListener('focusin', onFocusIn, true);
      document.removeEventListener('focusout', hide, true);
      window.removeEventListener('scroll', hide, true);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, []);

  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!tip || !box) {
      setLeft(null);
      return;
    }
    box.style.left = '0px';
    const next = tipLeft(tip.x, box.offsetWidth, document.documentElement.clientWidth);
    box.style.left = `${next}px`;
    setLeft(next);
  }, [tip]);

  if (!tip) return null;
  return createPortal(
    <div
      ref={boxRef}
      role="tooltip"
      style={{
        position: 'fixed',
        left: left ?? tip.x,
        top: tip.y,
        transform: `translate(-50%, ${tip.place === 'top' ? 'calc(-100% - 7px)' : '7px'})`,
      }}
      className="pointer-events-none z-[10000] max-w-[280px] whitespace-pre-line rounded-[6px] border border-border2 bg-panel2 px-2 py-1 font-mono text-[11px] leading-snug text-text shadow-[var(--shadow)]"
    >
      {tip.text}
    </div>,
    document.body,
  );
}
