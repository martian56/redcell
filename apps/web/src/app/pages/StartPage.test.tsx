import { beforeEach, describe, expect, it, vi } from 'vitest';
import { configure, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { StartPage } from './StartPage';

function Landed() {
  const { id } = useParams();
  return <div>session {id}</div>;
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/new']}>
        <Routes>
          <Route path="/new" element={<StartPage />} />
          <Route path="/sessions/:id" element={<Landed />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const box = () => screen.getByRole('textbox', { name: 'What are you testing?' }) as HTMLTextAreaElement;
const panels = () => Object.values(useWorkspace.getState().tiles).flatMap((t) => t.panels);

beforeEach(() => {
  configure({ asyncUtilTimeout: 4000 });
  h.client = createMockClient();
  useWorkspace.getState().freshLayout('network');
});

describe('StartPage', () => {
  it('turns the first message into a planning draft with only the chat open', async () => {
    const createDraft = vi.spyOn(h.client.sessions, 'createDraft');
    renderPage();
    expect(box()).toHaveAttribute('placeholder', 'A URL, an IP, a repo or a CTF room');
    expect(screen.getByRole('heading', { name: 'What are you testing?' })).toHaveClass('text-[26px]');
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    const landed = await screen.findByText(/^session ses-/);
    expect(createDraft).toHaveBeenCalledWith({ text: 'Pentest https://shop.acme.io' });
    const id = landed.textContent!.replace('session ', '');
    const session = await h.client.sessions.get(id);
    expect(session.status).toBe('planning');
    const chat = await h.client.chat.sessionHistory(id);
    expect(chat.map((m) => m.text)).toEqual(['Pentest https://shop.acme.io']);
    expect(panels()).toEqual(['chat']);
    expect(useWorkspace.getState().kind).toBe('planning');
  });

  it('keeps unsent text when the page is left', () => {
    const { unmount } = renderPage();
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    unmount();
    renderPage();
    expect(box().value).toBe('Pentest https://shop.acme.io');
  });

  it('starts empty after the session was created', async () => {
    const { unmount } = renderPage();
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    await screen.findByText(/^session ses-/);
    unmount();
    renderPage();
    expect(box().value).toBe('');
  });

  it('keeps text typed while the session was being created', async () => {
    const create = h.client.sessions.createDraft.bind(h.client.sessions);
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const createDraft = vi.spyOn(h.client.sessions, 'createDraft').mockImplementation(async (input) => {
      await gate;
      return create(input);
    });
    const { unmount } = renderPage();
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    await waitFor(() => expect(createDraft).toHaveBeenCalled());
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io and the API' } });
    release();
    await screen.findByText(/^session ses-/);
    unmount();
    renderPage();
    expect(box().value).toBe('Pentest https://shop.acme.io and the API');
  });

  it('keeps the text when the session could not be created', async () => {
    vi.spyOn(h.client.sessions, 'createDraft').mockRejectedValue(new Error('offline'));
    const { unmount } = renderPage();
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    await waitFor(() => expect(h.toast).toHaveBeenCalled());
    unmount();
    renderPage();
    expect(box().value).toBe('Pentest https://shop.acme.io');
  });

  it('leaves the layout of the session opened before alone', async () => {
    useWorkspace.getState().openSession('ses-before');
    useWorkspace.getState().freshLayout('network');
    const { layout, tiles } = useWorkspace.getState();
    renderPage();
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    const landed = await screen.findByText(/^session ses-/);
    expect(useWorkspace.getState().sessionId).toBe(landed.textContent!.replace('session ', ''));
    expect(useWorkspace.getState().saved['ses-before']).toMatchObject({ kind: 'network', layout, tiles });
  });

  it('keeps the layout of an earlier version for the next existing session', async () => {
    const old = {
      kind: 'network',
      layout: 'old',
      tiles: { old: { panels: ['chat' as const, 'loot' as const], active: 'loot' as const } },
    };
    useWorkspace.setState({ sessionId: null, saved: {}, carried: old });
    renderPage();
    fireEvent.change(box(), { target: { value: 'Pentest https://shop.acme.io' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    await screen.findByText(/^session ses-/);
    expect(panels()).toEqual(['chat']);
    useWorkspace.getState().openSession('ses-existing');
    expect(panels()).toEqual(['chat', 'loot']);
  });

  it('fills the composer from a quick start without sending', async () => {
    const createDraft = vi.spyOn(h.client.sessions, 'createDraft');
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: 'Solve a CTF machine' }));
    expect(box().value).toBe('Solve a CTF machine. The target is at ');
    expect(createDraft).not.toHaveBeenCalled();
  });

  it('opens an empty draft with the settings panel from /settings', async () => {
    const createDraft = vi.spyOn(h.client.sessions, 'createDraft');
    renderPage();
    fireEvent.change(box(), { target: { value: '/set' } });
    expect(await screen.findByRole('option', { name: /settings/ })).toBeInTheDocument();
    fireEvent.keyDown(box(), { key: 'Enter' });
    await screen.findByText(/^session ses-/);
    expect(createDraft).toHaveBeenCalledWith({});
    expect(panels()).toEqual(['chat', 'settings']);
  });

  it('does nothing for an empty message', async () => {
    const createDraft = vi.spyOn(h.client.sessions, 'createDraft');
    renderPage();
    fireEvent.keyDown(box(), { key: 'Enter' });
    await waitFor(() => expect(createDraft).not.toHaveBeenCalled());
  });

  it('starts a session from an attached screenshot and sends it with the first message', async () => {
    const createDraft = vi.spyOn(h.client.sessions, 'createDraft');
    const attach = vi.spyOn(h.client.files, 'attach');
    renderPage();
    const input = screen.getByLabelText('Choose images or files') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(['x'], 'scope.png', { type: 'image/png' })] } });
    await waitFor(() => expect(attach).toHaveBeenCalled());
    expect(createDraft).toHaveBeenCalledWith({});
    expect(await screen.findByRole('button', { name: 'Remove scope.png' })).toBeInTheDocument();
    fireEvent.change(box(), { target: { value: 'Here is the scope' } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    fireEvent.keyDown(box(), { key: 'Enter' });
    const landed = await screen.findByText(/^session ses-/);
    const id = landed.textContent!.replace('session ', '');
    const chat = await h.client.chat.sessionHistory(id);
    expect(chat[0]!.text).toBe('Here is the scope');
    expect(chat[0]!.attachments?.[0]?.filename).toBe('scope.png');
    expect(createDraft).toHaveBeenCalledTimes(1);
  });

  it('deletes the upload of an attachment that is removed before sending', async () => {
    const attach = vi.spyOn(h.client.files, 'attach');
    const remove = vi.spyOn(h.client.files, 'remove');
    renderPage();
    fireEvent.paste(box(), { clipboardData: { files: [new File(['x'], 'shot.png', { type: 'image/png' })] } });
    fireEvent.click(await screen.findByRole('button', { name: 'Remove shot.png' }));
    await waitFor(() => expect(attach).toHaveBeenCalled());
    const uploaded = await attach.mock.results[0]!.value;
    await waitFor(() => expect(remove).toHaveBeenCalledWith(uploaded.fileId));
  });

  it('takes pasted files and can send them without text', async () => {
    renderPage();
    fireEvent.paste(box(), { clipboardData: { files: [new File(['x'], 'shot.png', { type: 'image/png' })] } });
    expect(await screen.findByRole('button', { name: 'Remove shot.png' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    const landed = await screen.findByText(/^session ses-/);
    const chat = await h.client.chat.sessionHistory(landed.textContent!.replace('session ', ''));
    expect(chat[0]!.attachments?.[0]?.filename).toBe('shot.png');
  });

  it('removes the draft it made for an attachment when the page is left without sending', async () => {
    const remove = vi.spyOn(h.client.sessions, 'remove');
    const { unmount } = renderPage();
    fireEvent.drop(box().closest('.relative.flex.h-full') as HTMLElement, {
      dataTransfer: { types: ['Files'], files: [new File(['a'], 'notes.txt', { type: 'text/plain' })] },
    });
    expect(await screen.findByRole('button', { name: 'Remove notes.txt' })).toBeInTheDocument();
    unmount();
    await waitFor(() => expect(remove).toHaveBeenCalled());
  });
});
