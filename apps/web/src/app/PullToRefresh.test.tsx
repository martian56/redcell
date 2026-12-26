import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => true }));
const refreshApp = vi.hoisted(() => vi.fn(async () => undefined));
vi.mock('@/lib/refreshApp', () => ({ refreshApp }));

import { PullToRefresh } from './PullToRefresh';

function pull(el: Element, distance: number) {
  fireEvent.touchStart(el, { touches: [{ clientY: 0 }] });
  fireEvent.touchMove(el, { touches: [{ clientY: distance }] });
  fireEvent.touchEnd(el);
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
});
