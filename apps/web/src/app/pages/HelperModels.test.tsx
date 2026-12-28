import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type HelperStatus } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { HelperModels, helperNote } from './HelperModels';

beforeEach(() => {
  h.client = createMockClient();
});

function renderCard(helpers = {}, onChange = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <HelperModels helpers={helpers} onChange={onChange} saving={false} onSave={vi.fn()} />
    </QueryClientProvider>,
  );
  return onChange;
}

describe('Helper models settings', () => {
  it('lists the helper tasks with what automatic resolves to', async () => {
    renderCard();
    const voice = (await screen.findByText('Voice and audio')).closest('[data-helper]') as HTMLElement;
    await waitFor(() => expect(within(voice).getByText('Automatic (gpt-4o-mini-transcribe)')).toBeInTheDocument());
    expect(
      within(voice).getByText('Automatic: gpt-4o-mini-transcribe, the cheapest capable model on OpenAI.'),
    ).toBeInTheDocument();
    expect(document.querySelector('[data-helper="draw"]')).toBeNull();
  });

  it('says plainly which provider key would enable a missing helper', async () => {
    renderCard();
    const video = (await screen.findByText('Video')).closest('[data-helper]') as HTMLElement;
    await waitFor(() =>
      expect(within(video).getByText(/No model you have a key for can watch video\. A key for Google Gemini/)).toBeInTheDocument(),
    );
  });

  it('picks a model for a task and goes back to automatic', async () => {
    const onChange = renderCard();
    const images = (await screen.findByText('Images')).closest('[data-helper]') as HTMLElement;
    await waitFor(() => expect(within(images).getByText('Automatic (gpt-5.6)')).toBeInTheDocument());
    fireEvent.click(within(images).getByText('Automatic (gpt-5.6)'));
    fireEvent.click(await screen.findByText('gpt-5.6', { selector: 'button *, button' }));
    expect(onChange).toHaveBeenCalledWith({ see_image: { provider: 'openai', model: 'gpt-5.6' } });
  });

  it('offers Main model to send the content to the run model itself', async () => {
    const onChange = renderCard();
    const images = (await screen.findByText('Images')).closest('[data-helper]') as HTMLElement;
    await waitFor(() => expect(within(images).getByText('Automatic (gpt-5.6)')).toBeInTheDocument());
    fireEvent.click(within(images).getByText('Automatic (gpt-5.6)'));
    fireEvent.click(await screen.findByText('Main model', { selector: 'button *, button' }));
    expect(onChange).toHaveBeenCalledWith({ see_image: { provider: '', model: '', main: true } });
  });

  it('shows Main model when it is chosen', async () => {
    renderCard({ see_image: { provider: '', model: '', main: true } });
    const images = (await screen.findByText('Images')).closest('[data-helper]') as HTMLElement;
    expect(within(images).getByText('Main model')).toBeInTheDocument();
  });

  it('says when the capabilities of the main model are not known', () => {
    const status: HelperStatus = {
      task: 'see_image', label: 'Images', configured: null, effective: { provider: 'openai', model: 'gpt-5.6' },
      native: false, available: true, mainUnknown: true, enableWith: [], options: [],
      reason: 'REDCELL does not know what my-model can read. Pick Main model if it can read images itself. Automatic: gpt-5.6.',
    };
    expect(helperNote(status, false)).toMatch(/does not know what my-model can read/);
  });

  it('shows a chosen model in its row', async () => {
    renderCard({ hear_audio: { provider: 'openai', model: 'whisper-1' } });
    const voice = (await screen.findByText('Voice and audio')).closest('[data-helper]') as HTMLElement;
    expect(within(voice).getByText('whisper-1')).toBeInTheDocument();
  });

  it('describes native handling without naming a helper', () => {
    const status: HelperStatus = {
      task: 'see_image', label: 'Images', configured: null, effective: { provider: 'anthropic', model: 'claude-opus-5-5' },
      native: true, available: true, reason: '', enableWith: [], options: [],
    };
    expect(helperNote(status, false)).toBe('claude-opus-5-5 handles this itself, so no helper is needed.');
  });

  it('takes a typed model id for a provider that is set up', async () => {
    const onChange = renderCard();
    const images = (await screen.findByText('Images')).closest('[data-helper]') as HTMLElement;
    await waitFor(() => expect(within(images).getByText('Automatic (gpt-5.6)')).toBeInTheDocument());
    fireEvent.click(within(images).getByText('Automatic (gpt-5.6)'));
    fireEvent.change(await screen.findByPlaceholderText('Search models…'), { target: { value: 'text-model' } });
    const offers = await screen.findAllByRole('button', { name: /Use "text-model"/ });
    const openai = offers.find((o) => o.textContent?.includes('OpenAI'))!;
    expect(openai).toHaveTextContent('Not in the catalog. Price and context size are unknown.');
    fireEvent.click(openai);
    expect(onChange).toHaveBeenCalledWith({ see_image: { provider: 'openai', model: 'text-model' } });
  });

  it('marks Save as working while the settings are being saved', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <HelperModels helpers={{}} onChange={vi.fn()} saving onSave={vi.fn()} />
      </QueryClientProvider>,
    );
    const save = await screen.findByRole('button', { name: 'Save' });
    expect(save).toHaveAttribute('aria-busy', 'true');
    expect(save).toBeDisabled();
  });
});
