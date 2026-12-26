import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { KnowledgePage } from './KnowledgePage';

const DETAIL =
  'Search is unavailable: the query could not be embedded. Check the provider and its API key in Settings.';

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <KnowledgePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('KnowledgePage search', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it('shows the server message when a search fails and clears it after a successful retry', async () => {
    const search = vi
      .spyOn(h.client.memory, 'search')
      .mockRejectedValueOnce(Object.assign(new Error('503 Service Unavailable on /memory/search'), { status: 503, detail: DETAIL }))
      .mockResolvedValueOnce([]);
    renderAt('/knowledge?q=sqli');
    expect(await screen.findByRole('alert')).toHaveTextContent(DETAIL);
    expect(screen.queryByText(/503/)).toBeNull();
    expect(screen.getByPlaceholderText('Semantic search...')).toBeEnabled();

    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('No results found. Try a different query.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(search).toHaveBeenCalledTimes(2);
  });

  it('falls back to a plain sentence and goes away when the search is cleared', async () => {
    vi.spyOn(h.client.memory, 'search').mockRejectedValueOnce(new Error('Failed to fetch'));
    renderAt('/knowledge?q=sqli');
    expect(await screen.findByRole('alert')).toHaveTextContent('The search could not be completed. Please try again.');
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(screen.getByPlaceholderText('Semantic search...')).toHaveValue('');
  });
});

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.search}</div>;
}

function renderWithUrl(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <KnowledgePage />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('KnowledgePage origins', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it('shows where entries came from, with a link to the run they were learned in', async () => {
    renderWithUrl('/knowledge?tab=knowledge');
    const learned = (await screen.findByText(/^Search endpoints on Express/)).closest('tr')!;
    const link = await within(learned).findByRole('link');
    expect(link).toHaveAttribute('href', '/sessions/ses-initech?run=run-initech-1');
    expect(within(learned).getByText('Seen in 2 sessions')).toBeInTheDocument();
    expect(within(learned).getByText('70%')).toBeInTheDocument();
    expect(screen.getByText('Imported from owasp-wstg')).toBeInTheDocument();
    expect(screen.getAllByText('Written by the operator')).toHaveLength(2);
  });

  it('keeps the origin filter in the URL', async () => {
    renderWithUrl('/knowledge?tab=knowledge&origin=learned');
    expect(await screen.findByText(/^Brute forcing the login/)).toBeInTheDocument();
    expect(screen.queryByText(/^WSTG-SESS-10/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Learned from runs' })).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Imported' }));
    expect(await screen.findByText(/^WSTG-SESS-10/)).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('?tab=knowledge&origin=imported');

    fireEvent.click(screen.getByRole('button', { name: 'All' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge'));
  });

  it('selects the entry named in the URL, even when the list does not hold it', async () => {
    const list = await h.client.memory.knowledge();
    vi.spyOn(h.client.memory, 'knowledge').mockResolvedValue(list.slice(0, 1));
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-4');
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    expect(row).toHaveAttribute('aria-current', 'true');
    fireEvent.click(within(row).getByRole('button', { name: /^Ask for a test account/ }));
    expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge');
  });

  it('keeps a linked entry selected when deleting it fails, so it can be tried again', async () => {
    const list = await h.client.memory.knowledge();
    vi.spyOn(h.client.memory, 'knowledge').mockResolvedValue(list.slice(0, 1));
    const remove = vi.spyOn(h.client.memory, 'deleteKnowledge').mockRejectedValueOnce(new Error('500'));
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-4');
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(useToasts.getState().toasts.map((t) => t.title)).toContain('Failed to delete entry'));
    expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge&entry=ke-4');
    fireEvent.click(within(screen.getByText(/^Ask for a test account/).closest('tr')!).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge'));
    expect(remove).toHaveBeenCalledTimes(2);
  });

  it('does not pull the operator back when a delete finishes after they left the page', async () => {
    let finish: () => void = () => undefined;
    vi.spyOn(h.client.memory, 'deleteKnowledge').mockReturnValueOnce(new Promise<void>((r) => (finish = r)));
    const Path = () => <div data-testid="path">{useLocation().pathname}</div>;
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/knowledge?tab=knowledge&entry=ke-4']}>
          <Link to="/sessions">Leave</Link>
          <Routes>
            <Route path="/knowledge" element={<KnowledgePage />} />
            <Route path="/sessions" element={<p>Sessions</p>} />
          </Routes>
          <Path />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(h.client.memory.deleteKnowledge).toHaveBeenCalled());
    fireEvent.click(screen.getByText('Leave'));
    expect(screen.getByTestId('path')).toHaveTextContent('/sessions');
    await act(async () => {
      finish();
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(screen.getByTestId('path')).toHaveTextContent('/sessions');
  });

  it('says so when the linked entry was deleted', async () => {
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-gone');
    expect(await screen.findByText('The linked entry no longer exists.')).toBeInTheDocument();
  });

  it('still edits and deletes entries', async () => {
    renderWithUrl('/knowledge?tab=knowledge&entry=ke-4');
    const row = (await screen.findByText(/^Ask for a test account/)).closest('tr')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByPlaceholderText(/^Describe the technique/), { target: { value: 'Ask for two accounts.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update' }));
    const edited = (await screen.findByText('Ask for two accounts.', { selector: 'button' })).closest('tr')!;
    fireEvent.click(within(edited).getByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(screen.queryByText('Ask for two accounts.')).toBeNull());
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?tab=knowledge'));
  });
});
