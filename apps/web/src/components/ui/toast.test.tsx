import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { Toaster, notifyToast, useToasts } from './toast';

afterEach(() => {
  act(() => useToasts.setState({ toasts: [] }));
});

describe('Toaster', () => {
  it('shows a toast and dismisses it via the close button', () => {
    render(<Toaster />);
    act(() => notifyToast({ title: 'Saved', durationMs: 0 }));
    expect(screen.getByText('Saved')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /dismiss notification/i }));
    expect(screen.queryByText('Saved')).not.toBeInTheDocument();
  });

  it('runs the click action without the close button firing it', () => {
    let clicked = 0;
    render(<Toaster />);
    act(() => notifyToast({ title: 'Open run', durationMs: 0, onClick: () => (clicked += 1) }));

    fireEvent.click(screen.getByRole('button', { name: /dismiss notification/i }));
    expect(clicked).toBe(0);
    expect(screen.queryByText('Open run')).not.toBeInTheDocument();
  });
});

describe('toast limit and display times', () => {
  const titles = () => useToasts.getState().toasts.map((t) => t.title);
  const show = (toast: Parameters<typeof notifyToast>[0]) => act(() => notifyToast(toast));
  const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms));

  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('keeps the last five toasts', () => {
    ['1', '2', '3', '4', '5', '6'].forEach((title) => notifyToast({ title }));
    expect(titles()).toEqual(['2', '3', '4', '5', '6']);
  });

  it.each([
    ['default', 4000],
    ['error', 6000],
    ['critical', 10_000],
  ] as const)('shows a %s toast for %i ms', (tone, ms) => {
    render(<Toaster />);
    show({ title: 'Hi', tone });
    wait(ms - 1);
    expect(titles()).toEqual(['Hi']);
    wait(1);
    expect(titles()).toEqual([]);
  });

  it('keeps a toast with a duration of 0 until it is dismissed', () => {
    render(<Toaster />);
    show({ title: 'Hi', durationMs: 0 });
    wait(60_000);
    expect(titles()).toEqual(['Hi']);
    act(() => useToasts.getState().dismiss(useToasts.getState().toasts[0]!.id));
    expect(titles()).toEqual([]);
  });
});
