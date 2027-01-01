import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type EmbeddingChoice } from '@redcell/api-client';
import type { ReactNode } from 'react';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { EmbeddingModel } from './EmbeddingModel';
import { IndexProgress } from './IndexProgress';

beforeEach(() => {
  h.client = createMockClient();
});

function show(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}>{children}</QueryClientProvider>);
}

function renderCard(choice?: EmbeddingChoice) {
  const onChange = vi.fn();
  show(<EmbeddingModel choice={choice} onChange={onChange} saving={false} onSave={vi.fn()} />);
  return onChange;
}

describe('Embedding model settings', () => {
  it('uses the local model by default', async () => {
    renderCard();
    expect(screen.getByRole('button', { name: 'Knowledge search: Automatic' })).toBeInTheDocument();
    expect(await screen.findByText('sentence-transformers/all-MiniLM-L6-v2 (free, 384 dimensions)')).toBeInTheDocument();
  });

  it('offers models of providers with a key, with price and dimension', async () => {
    const onChange = renderCard();
    await screen.findByText(/384 dimensions/);
    fireEvent.click(screen.getByRole('button', { name: 'Knowledge search: Automatic' }));
    expect(screen.queryByText('gemini-embedding-001')).toBeNull();
    const option = screen.getByText('text-embedding-3-small').closest('button')!;
    expect(option).toHaveTextContent('$0.02 per million tokens, 8K context, 1536 dimensions');
    fireEvent.click(option);
    expect(onChange).toHaveBeenCalledWith({ mode: 'provider', provider: 'openai', model: 'text-embedding-3-small' });
  });

  it('can be set to local', async () => {
    const onChange = renderCard({ mode: 'provider', provider: 'openai', model: 'text-embedding-3-small' });
    expect(await screen.findByText(/entries made with another model are indexed again/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Knowledge search: text-embedding-3-small' }));
    fireEvent.click(screen.getByText('Local'));
    expect(onChange).toHaveBeenCalledWith({ mode: 'local' });
  });

  it('says why the saved model cannot be used', async () => {
    const choice: EmbeddingChoice = { mode: 'provider', provider: 'google', model: 'gemini-embedding-001' };
    const settings = await h.client.settings.get();
    await h.client.settings.save({ ...settings, llm: { ...settings.llm, embedding: choice } });
    renderCard(choice);
    expect(await screen.findByText(/Not usable right now: gemini-embedding-001 has no API key\./)).toBeInTheDocument();
  });
});

describe('Index progress', () => {
  const index = { model: 'm', total: 400, indexed: 120, running: true, available: true, reason: '' };

  it('counts the entries that are done', async () => {
    vi.spyOn(h.client.memory, 'index').mockResolvedValue(index);
    show(<IndexProgress />);
    expect(await screen.findByRole('status')).toHaveTextContent('Indexing 120 of 400 entries');
  });

  it('says so when entries are matched by keywords', async () => {
    vi.spyOn(h.client.memory, 'index').mockResolvedValue({ ...index, available: false, reason: 'only 90 MB of memory is free' });
    show(<IndexProgress />);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Entries are matched by keywords for now: only 90 MB of memory is free.',
    );
  });

  it('shows nothing when everything is indexed', async () => {
    const load = vi.spyOn(h.client.memory, 'index').mockResolvedValue({ ...index, indexed: 400 });
    show(<IndexProgress />);
    await waitFor(() => expect(load).toHaveBeenCalled());
    expect(screen.queryByRole('status')).toBeNull();
  });
});
