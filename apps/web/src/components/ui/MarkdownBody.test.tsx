import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useToasts } from './toast';
import MarkdownBody from './MarkdownBody';

describe('code block copy without a clipboard', () => {
  it('says so when the code could not be copied', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    useToasts.setState({ toasts: [] });
    render(<MarkdownBody>{'```sh\nnmap -sV host\n```'}</MarkdownBody>);
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    await waitFor(() => expect(useToasts.getState().toasts[0]?.title).toBe('Could not copy to clipboard'));
  });
});
