import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const h = vi.hoisted(() => ({
  api: {
    intel: {
      get: async () => ({
        entities: [
          { id: 'e-1', type: 'email', value: 'jane@example.com', label: '', source: 'hunter.io', meta: {}, createdAt: '2026-12-01T09:00:00Z' },
        ],
        relations: [],
      }),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: 'ses-1' }),
}));

import { IntelPanel } from './IntelPanel';

describe('IntelPanel', () => {
  it('copies the full value of an entry', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <IntelPanel />
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Copy jane@example.com' }));

    await waitFor(() => expect(writeText).toHaveBeenCalledWith('jane@example.com'));
  });
});
