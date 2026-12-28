import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Combobox } from './Combobox';
import { Dialog } from './Dialog';

describe('Dialog', () => {
  it('moves focus to the first field when it opens', () => {
    render(
      <Dialog open onClose={() => undefined} title="New run">
        <input aria-label="Name" />
        <textarea aria-label="Notes" />
      </Dialog>,
    );
    expect(document.activeElement).toBe(screen.getByLabelText('Name'));
  });

  it('keeps a field that focused itself', () => {
    render(
      <Dialog open onClose={() => undefined} title="New run">
        <input aria-label="Name" />
        <textarea aria-label="Notes" autoFocus />
      </Dialog>,
    );
    expect(document.activeElement).toBe(screen.getByLabelText('Notes'));
  });

  it('takes focus and keeps Tab inside when it has no field', async () => {
    const user = userEvent.setup();
    const page = (open: boolean) => (
      <>
        <button type="button">Opener</button>
        <Dialog open={open} onClose={() => undefined} title="Details" footer={<button type="button">Done</button>}>
          Nothing to fill in
        </Dialog>
        <button type="button">Elsewhere</button>
      </>
    );
    const { rerender } = render(page(false));
    screen.getByRole('button', { name: 'Opener' }).focus();
    rerender(page(true));
    expect(screen.getByRole('dialog')).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole('button', { name: 'Done' })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
  });

  it('keeps Tab inside a picker opened from the dialog', async () => {
    const user = userEvent.setup();
    render(
      <>
        <Dialog open onClose={() => undefined} title="New run">
          <Combobox
            items={['alpha', 'beta']}
            getKey={(i) => i}
            getLabel={(i) => i}
            onSelect={() => undefined}
            trigger="Model"
            placeholder="Search models"
          />
        </Dialog>
        <button type="button">Elsewhere</button>
      </>,
    );
    await user.click(screen.getByRole('button', { name: 'Model' }));
    const search = screen.getByPlaceholderText('Search models');
    expect(search).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole('button', { name: 'beta' })).toHaveFocus();
    await user.tab();
    expect(search).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('button', { name: 'alpha' })).toHaveFocus();
  });
});
