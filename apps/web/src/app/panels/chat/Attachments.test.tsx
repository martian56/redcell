import { describe, expect, it, vi } from 'vitest';
import type { ReactElement } from 'react';
import { fireEvent, render as baseRender, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ChatAttachment } from '@redcell/api-client';
import MarkdownBody from '@/components/ui/MarkdownBody';

vi.mock('@/lib/api', () => ({
  useApi: () => ({
    settings: { modelCatalog: async () => [] },
    files: {
      downloadUrl: (id: string) => `/files/${id}`,
      viewUrl: (id: string) => `/files/${id}/view`,
      thumbUrl: (id: string) => `/files/${id}/thumb`,
    },
  }),
}));

import { Lightbox, MessageAttachments, fromFile, referencedIds, showsInline } from './Attachments';

function render(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return baseRender(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const shot: ChatAttachment = {
  fileId: 'f-shot', filename: 'login.png', contentType: 'image/png', size: 2048, kind: 'image', inline: true,
};
const dump: ChatAttachment = {
  fileId: 'f-dump', filename: 'users.sql', contentType: 'application/sql', size: 48213, kind: 'file', inline: false,
};
const voice: ChatAttachment = {
  fileId: 'f-voice', filename: 'voice-message.wav', contentType: 'audio/wav', size: 9000, kind: 'audio', inline: true,
  voice: true, transcript: 'scan the admin panel',
};

describe('MessageAttachments', () => {
  it('shows images as thumbnails, audio as a player and other files as download rows', () => {
    const open = vi.fn();
    render(<MessageAttachments attachments={[shot, dump, voice]} mine={false} onOpen={open} />);
    const thumb = screen.getByRole('img', { name: 'login.png' });
    expect(thumb).toHaveAttribute('src', '/files/f-shot/thumb');
    fireEvent.click(screen.getByRole('button', { name: 'Open login.png' }));
    expect(open).toHaveBeenCalledWith(shot);
    expect(screen.getByRole('link', { name: 'Download users.sql' })).toHaveAttribute('href', '/files/f-dump');
    expect(screen.getByLabelText('Voice message')).toHaveAttribute('src', '/files/f-voice/view');
  });

  it('never renders a file that is not a sniffed raster image as an image', () => {
    const svg: ChatAttachment = { fileId: 'f-svg', filename: 'logo.svg', contentType: 'image/svg+xml', size: 10 };
    const html: ChatAttachment = { ...shot, fileId: 'f-h', contentType: 'application/octet-stream', kind: 'file', inline: false };
    render(<MessageAttachments attachments={[svg, html]} mine onOpen={() => undefined} />);
    expect(screen.queryByRole('img')).toBeNull();
    expect(showsInline(svg)).toBe(false);
  });

  it('shows what a helper read on the operator attachment when asked', () => {
    const read = { ...shot, derivedText: 'A login form for ACME Admin', derivedBy: 'google/gemini-3.6-flash' };
    render(<MessageAttachments attachments={[read]} mine onOpen={() => undefined} />);
    expect(screen.queryByText('A login form for ACME Admin')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Read by gemini-3.6-flash' }));
    expect(screen.getByText('A login form for ACME Admin')).toBeInTheDocument();
  });

  it('leaves out images the message text already draws', () => {
    render(<MessageAttachments attachments={[shot, dump]} mine={false} hidden={new Set(['f-shot'])} onOpen={() => undefined} />);
    expect(screen.queryByRole('img')).toBeNull();
    expect(referencedIds('Here: ![page](attachment:f-shot) and ![x](https://evil.test/p.png)')).toEqual(new Set(['f-shot']));
  });

  it('falls back to a file row when the audio cannot load', () => {
    render(<MessageAttachments attachments={[voice]} mine onOpen={() => undefined} />);
    fireEvent.error(screen.getByLabelText('Voice message'));
    expect(screen.getByRole('link', { name: 'Download voice-message.wav' })).toBeInTheDocument();
  });

  it('falls back to a file row when the thumbnail cannot load', async () => {
    render(<MessageAttachments attachments={[shot]} mine={false} onOpen={() => undefined} />);
    fireEvent.error(screen.getByRole('img', { name: 'login.png' }));
    await waitFor(() => expect(screen.getByRole('link', { name: 'Download login.png' })).toBeInTheDocument());
  });

  it('builds viewer attachments from finding files', () => {
    const att = fromFile({ id: 'e1', filename: 'proof.png', kind: 'artifact', contentType: 'image/png', size: 1,
      visibility: 'private', source: 'agent', createdAt: '' });
    expect(showsInline(att)).toBe(true);
  });
});

describe('Lightbox', () => {
  it('opens the full image fitted, toggles to actual size and offers a download', () => {
    const close = vi.fn();
    render(<Lightbox att={shot} onClose={close} />);
    const img = screen.getByRole('img', { name: 'login.png' });
    expect(img).toHaveAttribute('src', '/files/f-shot/view');
    expect(img.className).toContain('object-contain');
    fireEvent.click(screen.getByRole('button', { name: 'Actual size' }));
    expect(screen.getByRole('img', { name: 'login.png' }).className).toContain('max-w-none');
    expect(screen.getByRole('link', { name: 'Download' })).toHaveAttribute('href', '/files/f-shot');
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(close).toHaveBeenCalled();
  });

  it('falls back to a download when the full image cannot load', () => {
    render(<Lightbox att={shot} onClose={() => undefined} />);
    fireEvent.error(screen.getByRole('img', { name: 'login.png' }));
    expect(screen.getByText('This image cannot be shown here. Download it instead.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Download login.png' })).toHaveAttribute('href', '/files/f-shot');
  });

  it('renders nothing without an attachment', () => {
    const { container } = render(<Lightbox att={null} onClose={() => undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('markdown images', () => {
  it('never loads a remote image from assistant text', () => {
    render(<MarkdownBody>{'Look ![pixel](https://tracker.test/p.gif?d=secret)'}</MarkdownBody>);
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.getByText('[image: pixel]')).toBeInTheDocument();
  });

  it('draws only attachments of the same message', () => {
    const images = { 'f-shot': { render: (alt: string) => <span data-testid="own">{alt}</span> } };
    render(
      <MarkdownBody images={images}>
        {'![The login](attachment:f-shot) and ![other](attachment:f-other)'}
      </MarkdownBody>,
    );
    expect(screen.getByTestId('own')).toHaveTextContent('The login');
    expect(screen.getByText('[image: other]')).toBeInTheDocument();
    expect(screen.queryByRole('img')).toBeNull();
  });
});
