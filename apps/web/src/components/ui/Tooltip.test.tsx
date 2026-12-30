import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipLayer, tipLeft } from './Tooltip';

function dispatchPointer(el: Element, type: string, pointerType: string) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'pointerType', { value: pointerType });
  fireEvent(el, event);
}

describe('tipLeft', () => {
  it('keeps the centre when the tooltip fits', () => {
    expect(tipLeft(500, 200, 1000)).toBe(500);
  });

  it('moves a tooltip near the left edge back inside', () => {
    expect(tipLeft(118, 280, 1000)).toBe(148);
  });

  it('moves a tooltip near the right edge back inside', () => {
    expect(tipLeft(980, 280, 1000)).toBe(852);
  });

  it('centres a tooltip that is as wide as the window', () => {
    expect(tipLeft(40, 300, 300)).toBe(150);
  });
});

describe('TooltipLayer', () => {
  const rect = (left: number) => ({ left, right: left + 220, top: 300, bottom: 328, width: 220, height: 28, x: left, y: 300, toJSON: () => ({}) });

  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(280);
    vi.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(1000);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const hover = (left: number) => {
    render(
      <>
        <button type="button" data-tip="A long run name in a long session name">Run</button>
        <TooltipLayer />
      </>,
    );
    const button = screen.getByRole('button', { name: 'Run' });
    vi.spyOn(button, 'getBoundingClientRect').mockReturnValue(rect(left) as DOMRect);
    fireEvent.mouseOver(button);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    return screen.getByRole('tooltip');
  };

  it('keeps the tooltip of a sidebar row inside the left edge', () => {
    expect(hover(8).style.left).toBe('148px');
  });

  it('keeps a tooltip inside the right edge', () => {
    expect(hover(770).style.left).toBe('852px');
  });

  it('leaves a tooltip in the middle of the window centred on its element', () => {
    expect(hover(400).style.left).toBe('510px');
  });
});

describe('TooltipLayer triggers', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('opens on mouse hover after delay and hides when pointer leaves', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <span>Outside</span>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Theme' });
    fireEvent.mouseOver(button);
    act(() => {
      vi.advanceTimersByTime(399);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Toggle theme');

    fireEvent.mouseOver(screen.getByText('Outside'));
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('opens immediately on keyboard Tab focus and hides on Escape', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <TooltipLayer />
      </div>,
    );

    await user.tab();
    act(() => {
      vi.advanceTimersByTime(0);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Toggle theme');

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('opens on Tab focus when data-tip is on a wrapper element', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <div>
        <span data-tip="Add a tab">
          <button type="button">Add</button>
        </span>
        <TooltipLayer />
      </div>,
    );

    await user.tab();
    act(() => {
      vi.advanceTimersByTime(0);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Add a tab');
  });

  it('does not open on a mouse click', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Theme' });
    await user.click(button);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('does not open on focusin when the focused element is not focus-visible', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Theme' });
    const origMatches = button.matches.bind(button);
    vi.spyOn(button, 'matches').mockImplementation((selector) =>
      selector === ':focus-visible' ? false : origMatches(selector),
    );

    fireEvent.focusIn(button);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('hides an open tooltip when the button is pressed and keeps it closed until re-hovered', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          <span>Icon</span>
        </button>
        <span>Outside</span>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Icon' });
    fireEvent.mouseOver(button);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Toggle theme');

    dispatchPointer(button, 'pointerdown', 'mouse');
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.mouseOver(screen.getByText('Icon'));
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.mouseOver(screen.getByText('Outside'));
    fireEvent.mouseOver(button);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Toggle theme');
  });

  it('re-enables hover after pressing a button when the pointer leaves the window', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          <span>Icon</span>
        </button>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Icon' });
    const icon = screen.getByText('Icon');

    fireEvent.mouseOver(button);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Toggle theme');

    dispatchPointer(button, 'pointerdown', 'mouse');
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.mouseOut(button, { relatedTarget: icon });
    fireEvent.mouseOver(icon);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.mouseOut(icon, { relatedTarget: null });
    fireEvent.mouseOver(button);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Toggle theme');
  });

  it('does not open from a touch tap or the synthetic mouseover that follows', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Theme' });
    dispatchPointer(button, 'pointerover', 'touch');
    dispatchPointer(button, 'pointerdown', 'touch');
    fireEvent.touchStart(button);
    act(() => {
      vi.advanceTimersByTime(600);
    });
    dispatchPointer(button, 'pointerup', 'touch');
    fireEvent.touchEnd(button);

    act(() => {
      vi.advanceTimersByTime(50);
    });
    fireEvent.mouseOver(button);
    fireEvent.mouseDown(button);
    fireEvent.focusIn(button);
    fireEvent.mouseUp(button);
    fireEvent.click(button);

    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('ignores mouseover events flagged as touch via sourceCapabilities', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <TooltipLayer />
      </div>,
    );

    const button = screen.getByRole('button', { name: 'Theme' });
    const event = new MouseEvent('mouseover', { bubbles: true });
    Object.defineProperty(event, 'sourceCapabilities', {
      value: { firesTouchEvents: true },
    });
    fireEvent(button, event);

    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('allows mouse hover after a touch tap once a real mouse pointer enters', () => {
    vi.useFakeTimers();
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <button type="button" data-tip="Search">
          Search
        </button>
        <TooltipLayer />
      </div>,
    );

    const themeButton = screen.getByRole('button', { name: 'Theme' });
    const searchButton = screen.getByRole('button', { name: 'Search' });

    dispatchPointer(themeButton, 'pointerdown', 'touch');
    fireEvent.touchStart(themeButton);
    dispatchPointer(themeButton, 'pointerup', 'touch');
    fireEvent.touchEnd(themeButton);
    fireEvent.mouseOver(themeButton);

    act(() => {
      vi.advanceTimersByTime(100);
    });
    dispatchPointer(searchButton, 'pointerover', 'mouse');
    fireEvent.mouseOver(searchButton);
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Search');
  });

  it('opens on Tab focus right after clicking another button', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <div>
        <button type="button" data-tip="Toggle theme">
          Theme
        </button>
        <button type="button" data-tip="Search">
          Search
        </button>
        <TooltipLayer />
      </div>,
    );

    await user.click(screen.getByRole('button', { name: 'Theme' }));
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    await user.tab();
    act(() => {
      vi.advanceTimersByTime(0);
    });
    expect(screen.getByRole('tooltip')).toHaveTextContent('Search');
  });
});
