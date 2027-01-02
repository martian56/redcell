import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useToasts } from './toast';
import MarkdownBody from './MarkdownBody';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('code block copy without a clipboard', () => {
  it('says so when the code could not be copied', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    useToasts.setState({ toasts: [] });
    render(<MarkdownBody>{'```sh\nnmap -sV host\n```'}</MarkdownBody>);
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    await waitFor(() => expect(useToasts.getState().toasts[0]?.title).toBe('Could not copy to clipboard'));
  });
});

describe('MarkdownBody', () => {
  it('labels fenced code blocks with the language or text when omitted', () => {
    const md = ['```bash', 'echo hi', '```', '', '```', 'plain', '```'].join('\n');
    render(<MarkdownBody>{md}</MarkdownBody>);

    expect(screen.getByText('bash')).toBeInTheDocument();
    expect(screen.getByText('text')).toBeInTheDocument();
  });

  it('copies code without the trailing newline and updates the button label', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    const md = ['```bash', 'echo hello', '```'].join('\n');
    render(<MarkdownBody>{md}</MarkdownBody>);

    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));

    expect(writeText).toHaveBeenCalledWith('echo hello');
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument();
  });

  it('replaces external images with placeholder text instead of an img element', () => {
    render(
      <MarkdownBody>{'![other](https://example.com/a.png)\n\n![](https://example.com/b.png)'}</MarkdownBody>,
    );

    expect(screen.getByText('[image: other]')).toBeInTheDocument();
    expect(screen.getByText('[image]')).toBeInTheDocument();
    expect(screen.queryByRole('img')).toBeNull();
  });

  it('renders attachment images through the matching images entry', () => {
    render(
      <MarkdownBody
        images={{
          f1: { render: (alt) => <img src="/thumb/f1" alt={alt} /> },
        }}
      >
        {'![shot](attachment:f1)'}
      </MarkdownBody>,
    );

    const img = screen.getByRole('img', { name: 'shot' });
    expect(img).toHaveAttribute('src', '/thumb/f1');
  });

  it('opens links in a new tab with safe rel attributes', () => {
    render(<MarkdownBody>{'[docs](https://example.com)'}</MarkdownBody>);

    const link = screen.getByRole('link', { name: 'docs' });
    expect(link).toHaveAttribute('href', 'https://example.com');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });
});
