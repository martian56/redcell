import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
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
});
