import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient, type ChatAttachment } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  ui: { activeRunId: 'run-acme-1' as string | null, activeSessionId: 'ses-acme' as string | null },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { ChatPanel } from './ChatPanel';

beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
  configure({ asyncUtilTimeout: 4000 });
});

beforeEach(() => {
  h.client = createMockClient();
  useToasts.setState({ toasts: [] });
});

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ChatPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const png = () => new File([new Uint8Array([137, 80, 78, 71])], 'shot.png', { type: 'image/png' });

describe('rich content in the chat', () => {
  it('shows the operator image, the voice message with its transcript and the agent screenshot', async () => {
    renderPanel();
    expect(await screen.findByRole('img', { name: 'admin-login.png' })).toBeInTheDocument();
    expect(screen.getByLabelText('Voice message')).toBeInTheDocument();
    expect(screen.getByText('Skip the password spraying for now, the client asked us not to lock accounts.')).toBeInTheDocument();
    const shot = screen.getByRole('img', { name: 'shot-8f2c1a.png' });
    expect(shot.getAttribute('src')).toMatch(/^data:image\/png;base64,/);
    expect(screen.getByRole('link', { name: 'Download users.sql' })).toBeInTheDocument();
  });

  it('opens a screenshot in the viewer', async () => {
    renderPanel();
    fireEvent.click(await screen.findByRole('button', { name: 'Open shot-8f2c1a.png' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: 'shot-8f2c1a.png' })).toBeInTheDocument();
    expect(within(dialog).getByRole('link', { name: 'Download' })).toBeInTheDocument();
  });
});

describe('attaching from the composer', () => {
  it('adds an image from the menu, shows it as a chip and sends it with the message', async () => {
    const attach = vi.spyOn(h.client.files, 'attach');
    const send = vi.spyOn(h.client.chat, 'send');
    renderPanel();
    await screen.findByRole('img', { name: 'admin-login.png' });
    fireEvent.click(screen.getByRole('button', { name: 'Add context' }));
    expect(screen.getByRole('button', { name: 'Add image or file' })).toBeInTheDocument();
    const input = document.querySelector('input[type="file"]:not([aria-label])') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [png()] } });
    await waitFor(() => expect(attach).toHaveBeenCalledWith('ses-acme', expect.any(File), 'shot.png'));
    expect(screen.getByRole('button', { name: 'Remove shot.png' })).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Message' }), { target: { value: 'what is this' } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(send).toHaveBeenCalled());
    const [, text, opts] = send.mock.calls[0]!;
    expect(text).toBe('what is this');
    expect(opts?.attachments?.[0]).toMatchObject({ filename: 'shot.png', kind: 'image' });
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Remove shot.png' })).toBeNull());
  });

  it('takes pasted and dropped files', async () => {
    const attach = vi.spyOn(h.client.files, 'attach');
    renderPanel();
    const box = await screen.findByRole('textbox', { name: 'Message' });
    fireEvent.paste(box, { clipboardData: { files: [png()] } });
    await waitFor(() => expect(attach).toHaveBeenCalledTimes(1));
    const panel = box.closest('.relative.flex.h-full') as HTMLElement;
    const notes = new File(['a'], 'notes.txt', { type: 'text/plain' });
    fireEvent.dragOver(panel, { dataTransfer: { types: ['Files'], files: [notes] } });
    expect(screen.getByText('Drop files to attach')).toBeInTheDocument();
    fireEvent.drop(panel, { dataTransfer: { types: ['Files'], files: [notes] } });
    await waitFor(() => expect(attach).toHaveBeenCalledTimes(2));
    expect(screen.getByRole('button', { name: 'Remove notes.txt' })).toBeInTheDocument();
  });

  it('shows why a file was refused and keeps sending blocked only while uploading', async () => {
    vi.spyOn(h.client.files, 'attach').mockRejectedValueOnce(
      Object.assign(new Error('413'), { detail: 'big.png is too large. Images can be up to 10 MB.' }),
    );
    renderPanel();
    const box = await screen.findByRole('textbox', { name: 'Message' });
    fireEvent.paste(box, { clipboardData: { files: [new File(['x'], 'big.png', { type: 'image/png' })] } });
    expect(await screen.findByText('big.png is too large. Images can be up to 10 MB.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Remove big.png' }));
    expect(screen.queryByText(/too large/)).toBeNull();
  });
});

describe('removing an attachment before it is sent', () => {
  it('deletes the upload of a ready file and keeps the ones that stay', async () => {
    const attach = vi.spyOn(h.client.files, 'attach');
    const remove = vi.spyOn(h.client.files, 'remove');
    renderPanel();
    const box = await screen.findByRole('textbox', { name: 'Message' });
    fireEvent.paste(box, { clipboardData: { files: [png(), new File(['a'], 'notes.txt', { type: 'text/plain' })] } });
    await screen.findByRole('button', { name: 'Remove notes.txt' });
    await waitFor(() => expect(attach).toHaveBeenCalledTimes(2));
    const uploaded = await Promise.all(attach.mock.results.map((r) => r.value as Promise<{ fileId: string; filename: string }>));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Remove shot.png' }));
    await waitFor(() => expect(remove).toHaveBeenCalledTimes(1));
    expect(remove).toHaveBeenCalledWith(uploaded.find((a) => a.filename === 'shot.png')!.fileId);
    expect(screen.getByRole('button', { name: 'Remove notes.txt' })).toBeInTheDocument();
  });

  it('deletes an upload that finishes after its chip was removed', async () => {
    let finish: (att: ChatAttachment) => void = () => undefined;
    vi.spyOn(h.client.files, 'attach').mockReturnValueOnce(new Promise((yes) => { finish = yes; }));
    const remove = vi.spyOn(h.client.files, 'remove');
    renderPanel();
    const box = await screen.findByRole('textbox', { name: 'Message' });
    fireEvent.paste(box, { clipboardData: { files: [png()] } });
    fireEvent.click(await screen.findByRole('button', { name: 'Remove shot.png' }));
    expect(remove).not.toHaveBeenCalled();
    await act(async () => finish({ fileId: 'f-late', filename: 'shot.png', contentType: 'image/png', size: 4 }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith('f-late'));
    expect(screen.queryByRole('button', { name: 'Remove shot.png' })).toBeNull();
  });

  it('deletes nothing when a refused file is cleared or a file is sent', async () => {
    const remove = vi.spyOn(h.client.files, 'remove');
    vi.spyOn(h.client.files, 'attach').mockRejectedValueOnce(
      Object.assign(new Error('413'), { detail: 'big.png is too large.' }),
    );
    renderPanel();
    const box = await screen.findByRole('textbox', { name: 'Message' });
    fireEvent.paste(box, { clipboardData: { files: [new File(['x'], 'big.png', { type: 'image/png' })] } });
    await screen.findByText('big.png is too large.');
    fireEvent.click(screen.getByRole('button', { name: 'Remove big.png' }));
    fireEvent.paste(box, { clipboardData: { files: [png()] } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Remove shot.png' })).toBeNull());
    expect(remove).not.toHaveBeenCalled();
  });

  it('keeps the upload of a file whose message was rejected, so it can be sent again', async () => {
    const remove = vi.spyOn(h.client.files, 'remove');
    vi.spyOn(h.client.chat, 'send').mockRejectedValueOnce({ detail: 'nope' });
    renderPanel();
    const box = await screen.findByRole('textbox', { name: 'Message' });
    fireEvent.paste(box, { clipboardData: { files: [png()] } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(useToasts.getState().toasts.map((x) => x.title)).toContain('nope'));
    expect(await screen.findByRole('button', { name: 'Remove shot.png' })).toBeInTheDocument();
    expect(remove).not.toHaveBeenCalled();
  });
});

describe('read aloud', () => {
  it('is offered on assistant messages and disabled with the reason when no speech model exists', async () => {
    await h.client.settings.removeProviderKey('openai');
    renderPanel();
    await screen.findByRole('img', { name: 'admin-login.png' });
    const buttons = await screen.findAllByRole('button', { name: 'Read aloud' });
    expect(buttons.length).toBeGreaterThan(0);
    expect(buttons[0]).toBeDisabled();
    expect(buttons[0]!.getAttribute('data-tip')).toMatch(/read text aloud/);
  });
});

describe('image previews', () => {
  it('releases a preview when its chip is removed and when the message is sent', async () => {
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:preview');
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    try {
      renderPanel();
      const box = await screen.findByRole('textbox', { name: 'Message' });
      fireEvent.paste(box, { clipboardData: { files: [png()] } });
      await screen.findByRole('button', { name: 'Remove shot.png' });
      fireEvent.click(screen.getByRole('button', { name: 'Remove shot.png' }));
      expect(revoke).toHaveBeenCalledTimes(1);
      fireEvent.paste(box, { clipboardData: { files: [png()] } });
      await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
      const send = vi.spyOn(h.client.chat, 'send');
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));
      await waitFor(() => expect(send).toHaveBeenCalled());
      await waitFor(() => expect(revoke).toHaveBeenCalledTimes(2));
      expect(create).toHaveBeenCalled();
    } finally {
      create.mockRestore();
      revoke.mockRestore();
    }
  });
});
