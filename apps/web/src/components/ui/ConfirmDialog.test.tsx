import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useConfirm } from './ConfirmDialog';

function Page({ run }: { run: () => void }) {
  const [confirm, confirmDialog] = useConfirm();
  return (
    <>
      <button type="button" onClick={() => confirm({ title: 'Delete file', body: 'Sure?', action: 'Delete', run })}>
        Remove
      </button>
      <button type="button">Elsewhere</button>
      {confirmDialog}
    </>
  );
}

const button = (name: string) => screen.getByRole('button', { name });

async function openDialog() {
  const run = vi.fn();
  const user = userEvent.setup();
  render(<Page run={run} />);
  await user.click(button('Remove'));
  return { run, user };
}

it('keeps Tab and Shift+Tab inside the dialog', async () => {
  const { user } = await openDialog();
  expect(button('Cancel')).toHaveFocus();
  await user.tab();
  expect(button('Delete')).toHaveFocus();
  await user.tab();
  expect(button('Close')).toHaveFocus();
  await user.tab({ shift: true });
  expect(button('Delete')).toHaveFocus();
});

it('keeps Shift+Tab inside after a click on the dialog text', async () => {
  const { user } = await openDialog();
  await user.click(screen.getByText('Sure?'));
  await user.tab({ shift: true });
  expect(button('Delete')).toHaveFocus();
});

it('cancels on Escape and returns focus to the button that opened it', async () => {
  const { run, user } = await openDialog();
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(run).not.toHaveBeenCalled();
  expect(button('Remove')).toHaveFocus();
});
