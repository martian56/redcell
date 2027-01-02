import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MessageComposer } from './MessageComposer';

describe('MessageComposer', () => {
  it('calls onSubmit once and prevents default on Enter', () => {
    const onSubmit = vi.fn();
    render(<MessageComposer value="hello" onChange={vi.fn()} onSubmit={onSubmit} />);

    const box = screen.getByRole('textbox');
    const notPrevented = fireEvent.keyDown(box, { key: 'Enter' });

    expect(notPrevented).toBe(false);
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it('keeps default and skips onSubmit on Shift+Enter', () => {
    const onSubmit = vi.fn();
    render(<MessageComposer value="hello" onChange={vi.fn()} onSubmit={onSubmit} />);

    const box = screen.getByRole('textbox');
    const notPrevented = fireEvent.keyDown(box, { key: 'Enter', shiftKey: true });

    expect(notPrevented).toBe(true);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('skips onSubmit when the parent onKeyDown prevents default', () => {
    const onSubmit = vi.fn();
    const onKeyDown = vi.fn((e: React.KeyboardEvent<HTMLTextAreaElement>) => {
      e.preventDefault();
    });
    render(<MessageComposer value="hello" onChange={vi.fn()} onSubmit={onSubmit} onKeyDown={onKeyDown} />);

    const box = screen.getByRole('textbox');
    const notPrevented = fireEvent.keyDown(box, { key: 'Enter' });

    expect(notPrevented).toBe(false);
    expect(onKeyDown).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('keeps default and skips onPasteFiles when pasting without files', () => {
    const onPasteFiles = vi.fn();
    render(<MessageComposer value="" onChange={vi.fn()} onSubmit={vi.fn()} onPasteFiles={onPasteFiles} />);

    const box = screen.getByRole('textbox');
    const notPrevented = fireEvent.paste(box, { clipboardData: { files: [] } });

    expect(notPrevented).toBe(true);
    expect(onPasteFiles).not.toHaveBeenCalled();
  });

  it('disables the Send button when sendDisabled is true', () => {
    render(<MessageComposer value="" onChange={vi.fn()} onSubmit={vi.fn()} sendDisabled />);

    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });
});
