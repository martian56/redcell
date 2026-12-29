import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { AvailableModel } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  modelCatalog: vi.fn<() => Promise<AvailableModel[]>>(),
}));

vi.mock('@/lib/api', () => ({
  useApi: () => ({
    settings: {
      modelCatalog: () => h.modelCatalog(),
    },
  }),
}));

import { ModelFactsLine } from './ModelFacts';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function renderLine(provider: string | null | undefined, model: string | null | undefined) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ModelFactsLine provider={provider} model={model} className="block" />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  h.modelCatalog.mockReset();
});

describe('ModelFactsLine', () => {
  it('stays empty while the catalog is loading and shows facts once it arrives', async () => {
    const pending = deferred<AvailableModel[]>();
    h.modelCatalog.mockReturnValueOnce(pending.promise);

    const { container } = renderLine('openrouter', 'z-ai/glm-5.3');
    expect(container.textContent).toBe('');
    expect(screen.queryByText(/price unknown/i)).toBeNull();

    await act(async () => {
      pending.resolve([
        {
          provider: 'openrouter',
          providerLabel: 'OpenRouter',
          model: 'z-ai/glm-5.3',
          inputPrice: 0.55,
          outputPrice: 1.4,
          context: 1000000,
        },
      ]);
      await pending.promise;
    });

    expect(await screen.findByText('$0.55 in, $1.40 out, 1M context')).toBeInTheDocument();
  });

  it('shows unknown price and context for a catalog model with null pricing', async () => {
    h.modelCatalog.mockResolvedValueOnce([
      {
        provider: 'openrouter',
        providerLabel: 'OpenRouter',
        model: 'acme/new',
        inputPrice: null,
        outputPrice: null,
        context: null,
      },
    ]);

    renderLine('openrouter', 'acme/new');
    expect(await screen.findByText('price unknown, context unknown')).toBeInTheDocument();
  });

  it('says when a model is not in the loaded catalog', async () => {
    h.modelCatalog.mockResolvedValueOnce([]);

    renderLine('openrouter', 'custom/model');
    expect(await screen.findByText('Not in the catalog. Price and context size are unknown.')).toBeInTheDocument();
  });

  it('stays empty when the catalog request fails', async () => {
    const failed = deferred<AvailableModel[]>();
    h.modelCatalog.mockReturnValueOnce(failed.promise);

    const { container } = renderLine('openrouter', 'z-ai/glm-5.3');
    await act(async () => {
      failed.reject(new Error('503'));
      await failed.promise.catch(() => undefined);
    });

    expect(container.textContent).toBe('');
    expect(screen.queryByText(/price unknown/i)).toBeNull();
  });

  it('renders nothing when model is empty', async () => {
    h.modelCatalog.mockResolvedValueOnce([]);

    const { container } = renderLine('openrouter', null);
    expect(container.textContent).toBe('');
  });
});
