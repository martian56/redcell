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
    expect(box()).toHaveAttribute('placeholder', 'What are you testing?');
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
});
