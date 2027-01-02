import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  ui: { activeSessionId: 'ses-acme' as string | null },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/store/ui', () => ({ useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui) }));

import { ListenersPanel } from './ListenersPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ListenersPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
});

describe('ListenersPanel', () => {
  it('shows Listeners as the panel heading', async () => {
    renderPanel();
    expect(screen.getByText('Listeners')).toBeInTheDocument();
    expect(screen.queryByText('Catchers')).toBeNull();
    expect(await screen.findByText('0.0.0.0:4444')).toBeInTheDocument();
  });
});
