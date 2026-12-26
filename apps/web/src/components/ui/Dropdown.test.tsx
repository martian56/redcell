import { useState } from 'react';
import { expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { Dialog } from './Dialog';
import { Select } from './Dropdown';

function Form() {
  const [open, setOpen] = useState(true);
  return (
    <Dialog open={open} onClose={() => setOpen(false)} title="Add a server">
      <Select value="a" onChange={() => undefined} options={[{ value: 'a', label: 'Key' }, { value: 'b', label: 'Password' }]} />
    </Dialog>
  );
}

it('closes only the dropdown on the first Escape', () => {
  render(<Form />);
  const trigger = screen.getByRole('button', { name: 'Key' });
  fireEvent.click(trigger);
  fireEvent.keyDown(trigger, { key: 'Escape' });
  expect(screen.queryByRole('listbox')).toBeNull();
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  fireEvent.keyDown(trigger, { key: 'Escape' });
  expect(screen.queryByRole('dialog')).toBeNull();
});
