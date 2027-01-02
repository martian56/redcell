import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Combobox } from './Combobox';
import { Dialog } from './Dialog';

function open(items = ['alpha', 'alpha-mini'], onSelect = vi.fn(), withCustom = true) {
  render(
    <Combobox
      items={items}
      getKey={(m) => m}
      getLabel={(m) => m}
      custom={withCustom ? { items: (t) => (items.includes(t.trim()) ? [] : [t.trim()]), note: () => 'Not listed.' } : undefined}
      onSelect={onSelect}
      trigger={<span>pick</span>}
    />,
  );
  fireEvent.click(screen.getByText('pick'));
  return onSelect;
}

const type = (value: string) => fireEvent.change(screen.getByPlaceholderText('Search…'), { target: { value } });

describe('Combobox in a dialog', () => {
  it('returns focus to its trigger when Escape closes the list', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <Dialog open onClose={onClose} title="New run">
        <Combobox
          items={['alpha']}
          getKey={(m) => m}
          getLabel={(m) => m}
          onSelect={() => undefined}
          trigger="Model"
          placeholder="Search models"
        />
      </Dialog>,
    );
    const trigger = screen.getByRole('button', { name: 'Model' });
    await user.click(trigger);
    expect(screen.getByPlaceholderText('Search models')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByPlaceholderText('Search models')).toBeNull();
    expect(trigger).toHaveFocus();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('returns focus to its trigger when choosing an item', async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <Dialog open onClose={() => undefined} title="Settings">
        <Combobox
          items={['alpha']}
          getKey={(m) => m}
          getLabel={(m) => m}
          onSelect={onSelect}
          trigger="Model"
          placeholder="Search models"
        />
      </Dialog>,
    );
    const trigger = screen.getByRole('button', { name: 'Model' });
    await user.click(trigger);
    await user.tab();
    await user.keyboard('{Enter}');
    expect(onSelect).toHaveBeenCalledWith('alpha');
    expect(screen.queryByPlaceholderText('Search models')).toBeNull();
    expect(trigger).toHaveFocus();
  });
});

describe('Combobox with more than one page', () => {
  it('names the arrows and turns the page with them', () => {
    open(Array.from({ length: 8 }, (_, i) => `model-${i + 1}`));
    const previous = screen.getByRole('button', { name: 'Previous page' });
    const next = screen.getByRole('button', { name: 'Next page' });
    expect(previous).toBeDisabled();
    expect(screen.queryByText('model-7')).toBeNull();
    fireEvent.click(next);
    expect(screen.getByText('model-7')).toBeInTheDocument();
    expect(next).toBeDisabled();
    fireEvent.click(previous);
    expect(screen.getByText('model-1')).toBeInTheDocument();
  });
});

describe('Combobox with typed values', () => {
  it('offers the typed text and selects it', () => {
    const onSelect = open();
    expect(screen.queryByText(/^Use /)).toBeNull();
    type('beta');
    expect(screen.queryByText('No matches')).toBeNull();
    const row = screen.getByRole('button', { name: /Use "beta"/ });
    expect(row).toHaveTextContent('Not listed.');
    fireEvent.click(row);
    expect(onSelect).toHaveBeenCalledWith('beta');
  });

  it('puts the typed text after the matches and drops it on an exact match', () => {
    open();
    type('alph');
    const names = screen.getAllByRole('button').map((b) => b.textContent).filter((t) => t?.includes('alph'));
    expect(names).toEqual(['alpha', 'alpha-mini', 'Use "alph"Not listed.']);
    type('alpha');
    expect(screen.queryByText(/^Use /)).toBeNull();
  });

  it('still says when nothing matches without that option', () => {
    open(['alpha'], vi.fn(), false);
    type('beta');
    expect(screen.getByText('No matches')).toBeInTheDocument();
  });
});

describe('Combobox accessible label', () => {
  it('prepends the label to the trigger button name', () => {
    render(
      <Combobox
        label="Images"
        items={['alpha']}
        getKey={(m) => m}
        getLabel={(m) => m}
        onSelect={() => undefined}
        trigger={<span>Automatic</span>}
      />,
    );
    expect(screen.getByRole('button', { name: 'Images: Automatic' })).toBeInTheDocument();
  });
});
