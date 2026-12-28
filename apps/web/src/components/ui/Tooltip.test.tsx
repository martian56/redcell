import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipLayer, tipLeft } from './Tooltip';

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
