import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { Combobox } from './Combobox';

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
