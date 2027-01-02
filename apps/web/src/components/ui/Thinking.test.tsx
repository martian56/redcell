import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Thinking } from './Thinking';

afterEach(() => {
  vi.restoreAllMocks();
});

const markClass = () => screen.getByRole('status').querySelector('.thinking-mark')?.className;

describe('Thinking', () => {
  it('keeps the same mark while the row stays on screen', () => {
    const random = vi.spyOn(Math, 'random').mockReturnValue(0);
    const { rerender } = render(<Thinking label="Running" detail="nmap" />);
    const first = markClass();
    expect(first).toMatch(/^thinking-mark thinking-mark-(draw|patrol|breathe|turn|scan|lock)$/);

    random.mockReturnValue(0.99);
    rerender(<Thinking label="Running" detail="nmap -sV" />);
    expect(markClass()).toBe(first);
    expect(screen.getByText('Running')).toBeTruthy();
    expect(screen.getByText('nmap -sV')).toBeTruthy();
  });

  it('shows a different mark when the row moves on to another step', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0);
    const { rerender } = render(<Thinking label="Thinking" />);
    const first = markClass();
    rerender(<Thinking label="Running" detail="nmap" />);
    const second = markClass();
    expect(second).not.toBe(first);
    rerender(<Thinking label="Running" detail="curl" />);
    expect(markClass()).toBe(second);
  });

  it('shows a different mark the next time a row appears', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0);
    const { unmount } = render(<Thinking />);
    const first = markClass();
    unmount();
    render(<Thinking />);
    expect(markClass()).not.toBe(first);
  });

  it('keeps the status role and label, and hides the mark from screen readers', () => {
    render(<Thinking />);
    const row = screen.getByRole('status');
    expect(row.textContent).toBe('Thinking');
    for (const svg of row.querySelectorAll('svg')) {
      expect(svg.getAttribute('aria-hidden')).toBe('true');
    }
  });
});
