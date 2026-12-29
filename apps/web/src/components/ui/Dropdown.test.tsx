import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Dialog } from './Dialog';
import { Dropdown } from './Dropdown';

describe('Dropdown', () => {
  it('portals the listbox outside overflow-hidden ancestors and selects options', () => {
    const onChange = vi.fn();
    const { container } = render(
      <div className="overflow-hidden" data-testid="clip">
        <Dropdown
          options={[
            { value: 'a', label: 'First option' },
            { value: 'b', label: 'Second option' },
            { value: 'c', label: 'Third option' },
          ]}
          onChange={onChange}
          trigger={<span>Open menu</span>}
          width={320}
        />
      </div>,
    );
    const clip = screen.getByTestId('clip');
    fireEvent.click(screen.getByRole('button', { name: 'Open menu' }));

    const listbox = screen.getByRole('listbox');
    expect(clip.contains(listbox)).toBe(false);
    expect(container.contains(listbox)).toBe(false);
    expect(listbox.parentElement).toBe(document.body);
    expect(listbox.style.position).toBe('fixed');

    fireEvent.click(within(listbox).getByRole('button', { name: 'Third option' }));
    expect(onChange).toHaveBeenCalledWith('c');
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('flips upward when near the bottom edge and clamps right-aligned menus within the viewport', () => {
    const prevW = window.innerWidth;
    const prevH = window.innerHeight;
    Object.defineProperty(window, 'innerWidth', { value: 375, configurable: true });
    Object.defineProperty(window, 'innerHeight', { value: 667, configurable: true });
    try {
      render(
        <Dropdown
          align="right"
          width={320}
          options={[{ value: 'x', label: 'Item X' }]}
          onChange={() => undefined}
          trigger={<span>Actions</span>}
        />,
      );
      const trigger = screen.getByRole('button', { name: 'Actions' });
      const wrap = trigger.parentElement as HTMLElement;
      wrap.getBoundingClientRect = () =>
        ({ left: 40, right: 120, top: 600, bottom: 644, width: 80, height: 44, x: 40, y: 600, toJSON: () => ({}) }) as DOMRect;

      fireEvent.click(trigger);
      const listbox = screen.getByRole('listbox');
      expect(listbox.style.bottom).toBe('71px');
      expect(listbox.style.top).toBe('');
      expect(listbox.style.left).toBe('8px');
      expect(listbox.style.width).toBe('320px');
    } finally {
      Object.defineProperty(window, 'innerWidth', { value: prevW, configurable: true });
      Object.defineProperty(window, 'innerHeight', { value: prevH, configurable: true });
    }
  });

  it('closes on Escape without dismissing an enclosing Dialog and returns focus to the trigger', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <Dialog open onClose={onClose} title="Settings">
        <Dropdown
          options={[{ value: 'a', label: 'Option A' }]}
          onChange={() => undefined}
          trigger={<span>Choose</span>}
        />
      </Dialog>,
    );
    const trigger = screen.getByRole('button', { name: 'Choose' });
    await user.click(trigger);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(trigger).toHaveFocus();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('stays closed when it is enabled again after being disabled while open', () => {
    const menu = (disabled: boolean) => (
      <Dropdown
        disabled={disabled}
        options={[{ value: 'a', label: 'Option A' }]}
        onChange={() => undefined}
        trigger={<span>Choose</span>}
      />
    );
    const { rerender } = render(menu(false));
    fireEvent.click(screen.getByRole('button', { name: 'Choose' }));
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    rerender(menu(true));
    expect(screen.queryByRole('listbox')).toBeNull();
    rerender(menu(false));
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.getByRole('button', { name: 'Choose' })).toHaveAttribute('aria-expanded', 'false');
  });

  function renderBetweenFields(value?: 'a' | 'b' | 'c') {
    const onChange = vi.fn();
    render(
      <>
        <Dropdown
          value={value}
          options={[
            { value: 'a', label: 'Option A' },
            { value: 'b', label: 'Option B' },
            { value: 'c', label: 'Option C' },
          ]}
          onChange={onChange}
          trigger={<span>Choose</span>}
        />
        <input aria-label="Next field" />
      </>,
    );
    return { onChange, trigger: screen.getByRole('button', { name: 'Choose' }) };
  }

  it('opens, moves and selects from the keyboard, then returns focus to the trigger', async () => {
    const user = userEvent.setup();
    const { onChange, trigger } = renderBetweenFields();
    await user.tab();
    expect(trigger).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(screen.getByRole('button', { name: 'Option A' })).toHaveFocus();
    await user.tab();
    await user.keyboard('{Enter}');
    expect(onChange).toHaveBeenCalledWith('b');
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it('focuses the selected option and goes back to the trigger when Tab leaves the list', async () => {
    const user = userEvent.setup();
    const { trigger } = renderBetweenFields('c');
    await user.click(trigger);
    expect(screen.getByRole('button', { name: 'Option C' })).toHaveFocus();
    await user.tab();
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(trigger).toHaveFocus();
    await user.tab();
    expect(screen.getByLabelText('Next field')).toHaveFocus();
  });

  it('leaves focus on the field that was clicked outside the list', async () => {
    const user = userEvent.setup();
    renderBetweenFields();
    await user.click(screen.getByRole('button', { name: 'Choose' }));
    await user.click(screen.getByLabelText('Next field'));
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.getByLabelText('Next field')).toHaveFocus();
  });
});
