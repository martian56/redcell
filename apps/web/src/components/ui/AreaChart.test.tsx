import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AreaChart } from './AreaChart';

const data = [
  { label: 'Mon', value: 1 },
  { label: 'Tue', value: 4 },
  { label: 'Wed', value: 2 },
];

describe('AreaChart', () => {
  let width = 329;
  let resize: () => void = () => {};

  beforeEach(() => {
    width = 329;
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width);
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: () => void) {
          resize = callback;
        }
        observe() {}
        disconnect() {}
      },
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('draws one unit per pixel and follows the width of its container', () => {
    render(<AreaChart data={data} />);
    const chart = screen.getByRole('img');
    expect(chart).toHaveAttribute('viewBox', '0 0 329 200');
    expect(chart).toHaveStyle({ height: '200px' });

    width = 900;
    act(() => resize());
    expect(chart).toHaveAttribute('viewBox', '0 0 900 200');
  });

  it('shows the point under the pointer on a narrow chart', () => {
    render(<AreaChart data={data} />);
    const chart = screen.getByRole('img');
    vi.spyOn(chart, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 329, height: 200 } as DOMRect);
    fireEvent.mouseMove(chart, { clientX: 318 });
    expect(screen.getByText('2 findings')).toBeInTheDocument();
    fireEvent.mouseMove(chart, { clientX: 170 });
    expect(screen.getByText('4 findings')).toBeInTheDocument();
  });

  it('keeps the marker on its point when the width changes', () => {
    render(<AreaChart data={data} />);
    const chart = screen.getByRole('img');
    vi.spyOn(chart, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 329, height: 200 } as DOMRect);
    fireEvent.mouseMove(chart, { clientX: 170 });
    const marker = () => chart.querySelectorAll('circle')[1];
    expect(marker()).toHaveAttribute('cx', '173.5');

    width = 900;
    act(() => resize());
    expect(marker()).toHaveAttribute('cx', '459');
  });
});
