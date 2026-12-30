import { readFileSync } from 'node:fs';
import path from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createEvent, fireEvent, render, screen } from '@testing-library/react';
import { Dialog } from '@/components/ui/Dialog';

vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => true }));
const refreshApp = vi.hoisted(() => vi.fn(async () => undefined));
vi.mock('@/lib/refreshApp', () => ({ refreshApp }));

import { PullToRefresh } from './PullToRefresh';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../styles/mobile.css'), 'utf8');

function pull(el: Element, distance: number) {
  fireEvent.touchStart(el, { touches: [{ clientY: 0 }] });
  const move = createEvent.touchMove(el, { touches: [{ clientY: distance }] });
  fireEvent(el, move);
  fireEvent.touchEnd(el);
  return move;
}

describe('PullToRefresh', () => {
  beforeEach(() => {
    refreshApp.mockClear();
  });

  it('renders children inside the scroll container with a pull indicator', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <p>content</p>
      </PullToRefresh>,
    );
    expect(screen.getByText('content')).toBeInTheDocument();
    expect(container.querySelector('.body-normal .ptr')).not.toBeNull();
  });

  it('reloads the app when the page is pulled far enough', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <p>content</p>
      </PullToRefresh>,
    );
    pull(container.querySelector('.body-normal')!, 200);
    expect(refreshApp).toHaveBeenCalledTimes(1);
  });

  it('does nothing after a short pull', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <p>content</p>
      </PullToRefresh>,
    );
    pull(container.querySelector('.body-normal')!, 60);
    expect(refreshApp).not.toHaveBeenCalled();
  });

  it('ignores drags that start inside an open Dialog and does not cancel touchmove', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <p>page behind</p>
        <Dialog open onClose={() => undefined} title="Add plugin">
          <div className="overflow-y-auto" data-testid="dialog-list">
            <p>item one</p>
          </div>
        </Dialog>
      </PullToRefresh>,
    );
    const list = screen.getByTestId('dialog-list');
    const move = pull(list, 240);
    expect(move.defaultPrevented).toBe(false);
    expect(refreshApp).not.toHaveBeenCalled();
    expect((container.querySelector('.ptr') as HTMLElement).style.height).toBe('0px');
  });

  it.each([
    ['dialog', <div key="d" role="dialog"><p>inside</p></div>],
    ['alertdialog', <div key="a" role="alertdialog"><p>inside</p></div>],
    ['drawer backdrop', <div key="dr" className="mdrawer-backdrop"><p>inside</p></div>],
    ['menu role', <div key="m" role="menu"><p>inside</p></div>],
    ['filter menu', <div key="fm" className="menu"><p>inside</p></div>],
    ['listbox', <div key="lb" role="listbox"><p>inside</p></div>],
    ['popover', <div key="p" data-popover=""><p>inside</p></div>],
  ])('ignores drags that start inside a %s', (_, overlay) => {
    const { container } = render(
      <PullToRefresh className="body-normal">{overlay}</PullToRefresh>,
    );
    const move = pull(screen.getByText('inside'), 240);
    expect(move.defaultPrevented).toBe(false);
    expect(refreshApp).not.toHaveBeenCalled();
    expect((container.querySelector('.ptr') as HTMLElement).style.height).toBe('0px');
  });

  it('ignores drags that start on a text node inside an overlay', () => {
    render(
      <PullToRefresh className="body-normal">
        <div role="dialog">plain text</div>
      </PullToRefresh>,
    );
    const textNode = screen.getByRole('dialog').firstChild!;
    fireEvent.touchStart(textNode, { touches: [{ clientY: 0 }] });
    const move = createEvent.touchMove(textNode, { touches: [{ clientY: 240 }] });
    fireEvent(textNode, move);
    fireEvent.touchEnd(textNode);
    expect(move.defaultPrevented).toBe(false);
    expect(refreshApp).not.toHaveBeenCalled();
  });

  it('ignores drags that start inside a scrolled child area', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <div data-testid="scroller">
          <p>row</p>
        </div>
      </PullToRefresh>,
    );
    const scroller = screen.getByTestId('scroller');
    Object.defineProperty(scroller, 'scrollTop', { value: 40, configurable: true });
    const move = pull(screen.getByText('row'), 240);
    expect(move.defaultPrevented).toBe(false);
    expect(refreshApp).not.toHaveBeenCalled();
    expect((container.querySelector('.ptr') as HTMLElement).style.height).toBe('0px');
  });

  it('still refreshes when dragging from a child scroll area at its top', () => {
    render(
      <PullToRefresh className="body-normal">
        <div data-testid="scroller">
          <p>row</p>
        </div>
      </PullToRefresh>,
    );
    pull(screen.getByText('row'), 200);
    expect(refreshApp).toHaveBeenCalledTimes(1);
  });

  it('aborts pull if a child scroll area scrolls down before pulling down in the same touch', () => {
    render(
      <PullToRefresh className="body-normal">
        <div data-testid="scroller">
          <p>row</p>
        </div>
      </PullToRefresh>,
    );
    const scroller = screen.getByTestId('scroller');
    let scrollTop = 0;
    Object.defineProperty(scroller, 'scrollTop', { get: () => scrollTop, configurable: true });
    const row = screen.getByText('row');
    fireEvent.touchStart(row, { touches: [{ clientY: 100 }] });
    scrollTop = 50;
    const move = createEvent.touchMove(row, { touches: [{ clientY: 300 }] });
    fireEvent(row, move);
    fireEvent.touchEnd(row);
    expect(move.defaultPrevented).toBe(false);
    expect(refreshApp).not.toHaveBeenCalled();
  });

  it('contains overscroll inside dialogs and locks background scroll on phone', () => {
    const style = document.createElement('style');
    style.textContent = mobileCss;
    document.head.appendChild(style);
    document.documentElement.classList.add('rc-phone');
    try {
      const view = (open: boolean) => (
        <PullToRefresh className="body-normal">
          <p>page behind</p>
          <Dialog open={open} onClose={() => undefined} title="Add plugin">
            <p className="truncate">item one</p>
          </Dialog>
        </PullToRefresh>
      );
      const { container, rerender } = render(view(true));
      const body = container.querySelector('.body-normal') as HTMLElement;
      const panel = screen.getByRole('dialog');
      const scrollArea = panel.querySelector('.rc-modal-body') as HTMLElement;
      expect(body.contains(panel)).toBe(false);
      expect(getComputedStyle(scrollArea).overscrollBehavior).toBe('contain');
      expect(getComputedStyle(panel).overscrollBehavior).not.toBe('contain');
      expect(getComputedStyle(screen.getByText('item one')).overscrollBehavior).not.toBe('contain');
      expect(getComputedStyle(body).overflow).toBe('hidden');

      document.documentElement.classList.remove('rc-phone');
      expect(getComputedStyle(body).overflow).not.toBe('hidden');
      expect(getComputedStyle(scrollArea).overscrollBehavior).not.toBe('contain');

      document.documentElement.classList.add('rc-phone');
      rerender(view(false));
      expect(getComputedStyle(body).overflow).not.toBe('hidden');
    } finally {
      document.documentElement.classList.remove('rc-phone');
      style.remove();
    }
  });

  it.each(['palette-list', 'mdrawer-nav'])('contains overscroll in .%s on phone only', (name) => {
    const style = document.createElement('style');
    style.textContent = mobileCss;
    document.head.appendChild(style);
    document.documentElement.classList.add('rc-phone');
    try {
      render(
        <div className={name}>
          <span className="truncate">entry</span>
        </div>,
      );
      const entry = screen.getByText('entry');
      const area = entry.parentElement!;
      expect(getComputedStyle(area).overscrollBehavior).toBe('contain');
      expect(getComputedStyle(entry).overscrollBehavior).not.toBe('contain');

      document.documentElement.classList.remove('rc-phone');
      expect(getComputedStyle(area).overscrollBehavior).not.toBe('contain');
    } finally {
      document.documentElement.classList.remove('rc-phone');
      style.remove();
    }
  });

  it('clears pull distance when a second touch lands inside an overlay or scrolled child', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <p>page</p>
        <div className="menu">
          <p>menu item</p>
        </div>
        <div data-testid="scroller">
          <p>row</p>
        </div>
      </PullToRefresh>,
    );
    const ptr = container.querySelector('.ptr') as HTMLElement;
    const page = screen.getByText('page');
    const menuItem = screen.getByText('menu item');
    const scroller = screen.getByTestId('scroller');
    Object.defineProperty(scroller, 'scrollTop', { value: 40, configurable: true });
    const row = screen.getByText('row');

    fireEvent.touchStart(page, { touches: [{ clientY: 0 }] });
    fireEvent.touchMove(page, { touches: [{ clientY: 100 }] });
    expect(ptr.style.height).toBe('50px');
    fireEvent.touchStart(menuItem, { touches: [{ clientY: 100 }, { clientY: 20 }] });
    fireEvent.touchEnd(menuItem);
    fireEvent.touchEnd(page);
    expect(ptr.style.height).toBe('0px');
    expect(refreshApp).not.toHaveBeenCalled();

    fireEvent.touchStart(page, { touches: [{ clientY: 0 }] });
    fireEvent.touchMove(page, { touches: [{ clientY: 200 }] });
    expect(ptr.style.height).toBe('100px');
    fireEvent.touchStart(row, { touches: [{ clientY: 200 }, { clientY: 10 }] });
    fireEvent.touchEnd(row);
    fireEvent.touchEnd(page);
    expect(ptr.style.height).toBe('0px');

    fireEvent.touchStart(page, { touches: [{ clientY: 50 }] });
    fireEvent.touchEnd(page);
    expect(refreshApp).not.toHaveBeenCalled();
    expect(ptr.style.height).toBe('0px');
  });

  it('keeps the busy indicator visible when touched during an active refresh', () => {
    const { container } = render(
      <PullToRefresh className="body-normal">
        <p>page</p>
        <div className="menu">
          <p>menu item</p>
        </div>
      </PullToRefresh>,
    );
    const ptr = container.querySelector('.ptr') as HTMLElement;
    pull(screen.getByText('page'), 200);
    expect(refreshApp).toHaveBeenCalledTimes(1);
    expect(ptr.style.height).toBe('70px');

    fireEvent.touchStart(screen.getByText('menu item'), { touches: [{ clientY: 20 }] });
    expect(ptr.style.height).toBe('70px');
  });
});
