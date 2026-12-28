import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  ui: { activeSessionId: 'ses-acme' as string | null },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/store/ui', () => ({ useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui) }));

import { FilesPanel } from './FilesPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <FilesPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
});

describe('FilesPanel', () => {
  it('names the file in the label of its delete button', async () => {
    const files = await h.client.files.list('ses-acme');
    expect(files.length).toBeGreaterThan(0);
    const remove = vi.spyOn(h.client.files, 'remove');
    renderPanel();
    const target = files[0]!;
    fireEvent.click(await screen.findByRole('button', { name: `Delete ${target.filename}` }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith(target.id));
  });
});
