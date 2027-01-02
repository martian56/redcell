import { useState } from 'react';
import { expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { FilterMenu } from './shared';

function Page() {
  const [value, setValue] = useState('high');
  return (
    <>
      <FilterMenu
        prefix="Severity: "
        value={value}
        onChange={setValue}
        options={[
          { value: '', label: 'All' },
          { value: 'critical', label: 'Critical' },
          { value: 'high', label: 'High' },
        ]}
      />
      <button type="button">Next</button>
    </>
  );
}

const option = (name: string) => screen.getByRole('menuitemradio', { name });

it('closes with Escape and gives the focus back to the button', async () => {
  const user = userEvent.setup();
  render(<Page />);
  const button = screen.getByRole('button', { name: 'Severity: High' });
  expect(button).toHaveAttribute('aria-haspopup', 'menu');
  expect(button).toHaveAttribute('aria-expanded', 'false');

  button.focus();
  await user.keyboard('{Enter}');
  expect(button).toHaveAttribute('aria-expanded', 'true');
  expect(screen.getByRole('menu', { name: 'Severity' })).toBeVisible();
  expect(option('High')).toHaveFocus();
  expect(option('High')).toBeChecked();
  expect(option('Critical')).not.toBeChecked();

  await user.keyboard('{Escape}');
  expect(screen.queryByRole('menu')).toBeNull();
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(button).toHaveFocus();
});

it('moves through the options with the arrow keys and picks one', async () => {
  const user = userEvent.setup();
  render(<Page />);
  screen.getByRole('button', { name: 'Severity: High' }).focus();
  await user.keyboard('{ArrowDown}');
  expect(option('High')).toHaveFocus();
  await user.keyboard('{ArrowDown}');
  expect(option('All')).toHaveFocus();
  await user.keyboard('{ArrowUp}');
  expect(option('High')).toHaveFocus();
  await user.keyboard('{Home}{ArrowDown}{Enter}');
  expect(screen.queryByRole('menu')).toBeNull();
  expect(screen.getByRole('button', { name: 'Severity: Critical' })).toHaveFocus();
});

it('closes when the focus or a click leaves it', async () => {
  const user = userEvent.setup();
  render(<Page />);
  const button = screen.getByRole('button', { name: 'Severity: High' });
  await user.click(button);
  await user.tab();
  expect(screen.queryByRole('menu')).toBeNull();
  expect(screen.getByRole('button', { name: 'Next' })).toHaveFocus();

  await user.click(button);
  expect(screen.getByRole('menu')).toBeVisible();
  await user.click(document.body);
  expect(screen.queryByRole('menu')).toBeNull();
});

it('moves the focus to an option when the options arrive in an open menu', async () => {
  const user = userEvent.setup();
  const menu = (options: { value: string; label: string }[]) => (
    <FilterMenu prefix="Session: " value="b" onChange={() => undefined} options={options} />
  );
  const a = { value: 'a', label: 'Alpha' };
  const b = { value: 'b', label: 'Beta' };
  const { rerender } = render(menu([]));
  const button = screen.getByRole('button', { name: 'Session: All' });
  button.focus();
  await user.keyboard('{Enter}');
  expect(button).toHaveFocus();

  rerender(menu([a, b]));
  expect(option('Beta')).toHaveFocus();
  await user.keyboard('{ArrowUp}');
  expect(option('Alpha')).toHaveFocus();

  rerender(menu([a, b, { value: 'c', label: 'Gamma' }]));
  expect(option('Alpha')).toHaveFocus();

  rerender(menu([b, { value: 'c', label: 'Gamma' }, { value: 'd', label: 'Delta' }]));
  expect(option('Beta')).toHaveFocus();
});
