import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { Toaster, notifyToast, useToasts } from './toast';

afterEach(() => {
  act(() => useToasts.setState({ toasts: [] }));
  vi.useRealTimers();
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

  const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms));

  it('goes away by itself after its time', () => {
    vi.useFakeTimers();
    render(<Toaster />);
    act(() => notifyToast({ title: 'Saved' }));
    wait(3999);
    expect(screen.getByText('Saved')).toBeInTheDocument();
    wait(1);
    expect(screen.queryByText('Saved')).not.toBeInTheDocument();
  });

  it('stays while the pointer is over it and starts its time again afterwards', () => {
    vi.useFakeTimers();
    render(<Toaster />);
    act(() => notifyToast({ title: 'Saved' }));
    wait(3000);
    fireEvent.pointerEnter(screen.getByRole('status'));
    wait(20000);
    expect(screen.getByText('Saved')).toBeInTheDocument();
    fireEvent.pointerLeave(screen.getByRole('status'));
    wait(3999);
    expect(screen.getByText('Saved')).toBeInTheDocument();
    wait(1);
    expect(screen.queryByText('Saved')).not.toBeInTheDocument();
  });

  it('stays while the focus is inside it, also when the pointer leaves', () => {
    vi.useFakeTimers();
    render(<Toaster />);
    act(() => notifyToast({ title: 'Open run', onClick: () => undefined }));
    act(() => screen.getByRole('button', { name: 'Open run' }).focus());
    act(() => screen.getByRole('button', { name: /dismiss notification/i }).focus());
    fireEvent.pointerEnter(screen.getByRole('status'));
    fireEvent.pointerLeave(screen.getByRole('status'));
    wait(20000);
    expect(screen.getByRole('button', { name: /dismiss notification/i })).toHaveFocus();
    act(() => screen.getByRole('button', { name: /dismiss notification/i }).blur());
    wait(4000);
    expect(screen.queryByText('Open run')).not.toBeInTheDocument();
  });
});
