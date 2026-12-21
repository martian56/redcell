import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useReadAloud } from '@/store/readAloud';
import { nextSpeed, ReadAloudBar, SpeedPicker } from './ReadAloudControls';

const realUnlock = useReadAloud.getState().unlock;

afterEach(() => {
  useReadAloud.setState({ unlock: realUnlock, speed: 1, autoRead: false, current: null, blocked: null, queue: [] });
});

describe('SpeedPicker', () => {
  it('marks the saved speed and changes it on tap', () => {
    render(<SpeedPicker />);
    expect(screen.getByRole('radio', { name: '1x' })).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(screen.getByRole('radio', { name: '1.5x' }));
    expect(useReadAloud.getState().speed).toBe(1.5);
    expect(screen.getByRole('radio', { name: '1.5x' })).toHaveAttribute('aria-checked', 'true');
  });
});

describe('nextSpeed', () => {
  it('steps up and wraps back to the slowest', () => {
    expect(nextSpeed(1)).toBe(1.25);
    expect(nextSpeed(2)).toBe(0.75);
  });
});

describe('ReadAloudBar', () => {
  it('is hidden when nothing is being read', () => {
    render(<ReadAloudBar />);
    expect(screen.queryByTestId('read-aloud-bar')).toBeNull();
  });

  it('shows the speed while reading and cycles it', () => {
    useReadAloud.setState({ current: { id: 'm1', status: 'playing' } });
    render(<ReadAloudBar />);
    expect(screen.getByText('Reading aloud')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Reading speed 1x/ }));
    expect(useReadAloud.getState().speed).toBe(1.25);
  });

  it('offers a tap to enable sound when the browser blocked playback', () => {
    const unlock = vi.fn();
    useReadAloud.setState({ blocked: { id: 'm1', load: () => Promise.resolve(new Blob()) }, unlock });
    render(<ReadAloudBar />);
    fireEvent.click(screen.getByRole('button', { name: 'Tap to enable sound' }));
    expect(unlock).toHaveBeenCalledTimes(1);
  });
});
