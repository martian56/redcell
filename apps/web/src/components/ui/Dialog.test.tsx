import { readFileSync } from 'node:fs';
import path from 'node:path';
import { useState, type ReactNode } from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Combobox } from './Combobox';
import { Dialog } from './Dialog';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');

function Opener({ children }: { children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Opener
      </button>
      {open ? children(() => setOpen(false)) : null}
    </>
  );
}

function CheckThenReview({ onClose }: { onClose: () => void }) {
  const [checked, setChecked] = useState(false);
  if (checked) {
    return (
      <div>
        <Dialog open onClose={onClose} title="Review">
          Nothing to fill in
        </Dialog>
      </div>
    );
  }
  return (
    <Dialog open onClose={onClose} title="Checking">
      <button type="button" onClick={() => setChecked(true)}>
        Continue
      </button>
    </Dialog>
  );
}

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

  it.each([
    ['has no field', 'Nothing to fill in'],
    ['has a field that focuses itself', <input key="name" aria-label="Name" autoFocus />],
  ])('returns focus to the opener when it closes and %s', async (_, content) => {
    const user = userEvent.setup();
    render(
      <Opener>
        {(close) => (
          <Dialog open onClose={close} title="Details">
            {content}
          </Dialog>
        )}
      </Opener>,
    );
    const opener = screen.getByRole('button', { name: 'Opener' });
    await user.click(opener);
    expect(screen.getByRole('dialog')).toContainElement(document.activeElement as HTMLElement);
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(opener).toHaveFocus();
  });

  it('returns focus to the opener after another dialog took its place', async () => {
    const user = userEvent.setup();
    render(<Opener>{(close) => <CheckThenReview onClose={close} />}</Opener>);
    const opener = screen.getByRole('button', { name: 'Opener' });
    await user.click(opener);
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByRole('dialog', { name: 'Review' })).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(opener).toHaveFocus();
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

  it('keeps header and footer fixed while only the body scrolls on a phone', () => {
    const style = document.createElement('style');
    style.textContent = mobileCss;
    document.head.appendChild(style);
    document.documentElement.classList.add('rc-phone');
    try {
      render(
        <Dialog
          open
          onClose={() => undefined}
          title="Add plugin"
          footer={
            <>
              <button type="button">Cancel</button>
              <button type="button">Install</button>
            </>
          }
        >
          <div>List content</div>
        </Dialog>,
      );

      const panel = screen.getByRole('dialog', { name: 'Add plugin' });
      const head = panel.querySelector('.rc-modal-head') as HTMLElement;
      const body = panel.querySelector('.rc-modal-body') as HTMLElement;
      const foot = panel.querySelector('.rc-modal-foot') as HTMLElement;

      expect(head).not.toBeNull();
      expect(body).not.toBeNull();
      expect(foot).not.toBeNull();

      expect(head).toContainElement(screen.getByRole('heading', { name: 'Add plugin' }));
      expect(head).toContainElement(screen.getByRole('button', { name: 'Close' }));
      expect(body).toContainElement(screen.getByText('List content'));
      expect(foot).toContainElement(screen.getByRole('button', { name: 'Cancel' }));
      expect(foot).toContainElement(screen.getByRole('button', { name: 'Install' }));
      expect(body).not.toContainElement(screen.getByRole('button', { name: 'Cancel' }));

      const panelStyle = getComputedStyle(panel);
      expect(panelStyle.display).toBe('flex');
      expect(panelStyle.flexDirection).toBe('column');
      expect(panelStyle.overflow).toBe('hidden');
      expect(mobileCss).toMatch(/:where\(\.rc-phone\)\s+\.rc-modal-panel\s*\{[^}]*max-height:\s*92dvh/s);

      expect(getComputedStyle(head).flexShrink).toBe('0');
      expect(getComputedStyle(foot).flexShrink).toBe('0');

      const bodyStyle = getComputedStyle(body);
      expect(bodyStyle.flexGrow).toBe('1');
      expect(bodyStyle.flexShrink).toBe('1');
      expect(bodyStyle.minHeight).toBe('0px');
      expect(bodyStyle.overflowY).toBe('auto');

      document.documentElement.classList.remove('rc-phone');
      expect(getComputedStyle(panel).display).not.toBe('flex');
      expect(getComputedStyle(body).overflowY).not.toBe('auto');
    } finally {
      document.documentElement.classList.remove('rc-phone');
      style.remove();
    }
  });
});
