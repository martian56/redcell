import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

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
