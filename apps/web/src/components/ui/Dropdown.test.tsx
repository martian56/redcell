import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Dialog } from './Dialog';
import { Dropdown, Select } from './Dropdown';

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

    fireEvent.click(within(listbox).getByRole('option', { name: 'Third option' }));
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
    expect(screen.getByRole('option', { name: 'Option A' })).toHaveFocus();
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
    expect(screen.getByRole('option', { name: 'Option C' })).toHaveFocus();
    await user.tab();
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(trigger).toHaveFocus();
    await user.tab();
    expect(screen.getByLabelText('Next field')).toHaveFocus();
  });

  it('moves between the options with the arrow keys, Home and End', async () => {
    const user = userEvent.setup();
    const { onChange, trigger } = renderBetweenFields('b');
    await user.click(trigger);
    const option = (name: string) => screen.getByRole('option', { name });
    expect(option('Option B')).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(option('Option C')).toHaveFocus();
    await user.keyboard('{ArrowDown}');
    expect(option('Option A')).toHaveFocus();
    await user.keyboard('{ArrowUp}');
    expect(option('Option C')).toHaveFocus();
    await user.keyboard('{Home}');
    expect(option('Option A')).toHaveFocus();
    await user.keyboard('{End}');
    expect(option('Option C')).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
    await user.keyboard('{Enter}');
    expect(onChange).toHaveBeenCalledWith('c');
    expect(trigger).toHaveFocus();
  });

  it('marks only the chosen option as selected, also while the focus is on another one', async () => {
    const user = userEvent.setup();
    render(
      <Select
        value="b"
        options={[
          { value: 'a', label: 'Option A' },
          { value: 'b', label: 'Option B' },
        ]}
        onChange={() => undefined}
      />,
    );
    await user.click(screen.getByRole('button', { name: 'Option B' }));
    await user.keyboard('{ArrowUp}');
    expect(screen.getByRole('option', { name: 'Option A' })).toHaveFocus();
    expect(screen.getByRole('option', { name: 'Option A', selected: false })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'Option B', selected: true })).toBeInTheDocument();
  });

  it('marks a chosen option with an empty value as selected', () => {
    render(
      <Select
        value=""
        options={[
          { value: '', label: 'All sources' },
          { value: 'nmap', label: 'nmap' },
        ]}
        onChange={() => undefined}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'All sources' }));
    expect(screen.getByRole('option', { name: 'All sources', selected: true })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'nmap', selected: false })).toBeInTheDocument();
  });

  it('leaves focus on the field that was clicked outside the list', async () => {
    const user = userEvent.setup();
    renderBetweenFields();
    await user.click(screen.getByRole('button', { name: 'Choose' }));
    await user.click(screen.getByLabelText('Next field'));
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.getByLabelText('Next field')).toHaveFocus();
  });

  it('closes when scrolling takes its trigger out of the viewport and follows it while it is visible', () => {
    render(<Dropdown options={[{ value: 'a', label: 'First option' }]} onChange={() => {}} trigger={<span>Open menu</span>} />);
    const trigger = screen.getByRole('button', { name: 'Open menu' });
    const wrap = trigger.parentElement as HTMLElement;
    const at = (top: number) =>
      vi.spyOn(wrap, 'getBoundingClientRect').mockReturnValue({
        top,
        bottom: top + 28,
        left: 10,
        right: 110,
        width: 100,
        height: 28,
        x: 10,
        y: top,
        toJSON: () => ({}),
      });
    fireEvent.click(trigger);
    at(100);
    fireEvent.scroll(document);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    at(-100);
    fireEvent.scroll(document);
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it('closes when a scrolling list around it moves its trigger out of that list', () => {
    render(
      <div data-testid="list" style={{ overflowY: 'auto' }}>
        <Dropdown options={[{ value: 'a', label: 'First option' }]} onChange={() => {}} trigger={<span>Open menu</span>} />
      </div>,
    );
    const rect = (top: number, height: number) => ({
      top,
      bottom: top + height,
      left: 0,
      right: 300,
      width: 300,
      height,
      x: 0,
      y: top,
      toJSON: () => ({}),
    });
    const trigger = screen.getByRole('button', { name: 'Open menu' });
    const wrap = trigger.parentElement as HTMLElement;
    vi.spyOn(screen.getByTestId('list'), 'getBoundingClientRect').mockReturnValue(rect(200, 300));
    const at = (top: number) => vi.spyOn(wrap, 'getBoundingClientRect').mockReturnValue(rect(top, 28));
    fireEvent.click(trigger);
    at(250);
    fireEvent.scroll(screen.getByTestId('list'));
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    at(120);
    fireEvent.scroll(screen.getByTestId('list'));
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('leaves focus alone when the options are given again with nothing removed', () => {
    const options = () => [
      { value: 'a', label: 'First option' },
      { value: 'b', label: 'Second option' },
    ];
    const view = render(<Dropdown options={options()} onChange={() => {}} trigger={<span>Open menu</span>} />);
    fireEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    (document.activeElement as HTMLElement).blur();
    expect(document.body).toHaveFocus();
    view.rerender(<Dropdown options={options()} onChange={() => {}} trigger={<span>Open menu</span>} />);
    expect(document.body).toHaveFocus();
    expect(screen.getByRole('listbox')).toBeInTheDocument();
  });

  it('moves focus to a remaining option when the focused one is removed, and closes when none is left', () => {
    const options = [
      { value: 'a', label: 'First option' },
      { value: 'b', label: 'Second option' },
    ];
    const view = render(<Dropdown options={options} onChange={() => {}} trigger={<span>Open menu</span>} />);
    fireEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    expect(screen.getByRole('option', { name: 'First option' })).toHaveFocus();
    view.rerender(<Dropdown options={options.slice(1)} onChange={() => {}} trigger={<span>Open menu</span>} />);
    expect(screen.getByRole('option', { name: 'Second option' })).toHaveFocus();
    view.rerender(<Dropdown options={[]} onChange={() => {}} trigger={<span>Open menu</span>} />);
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(screen.getByRole('button', { name: 'Open menu' })).toHaveFocus();
  });
});
