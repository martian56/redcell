import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', async (original) => ({ ...(await original<typeof import('@/lib/api')>()), useApi: () => h.client }));

import { FindingsPanel } from './FindingsPanel';

it('gives the text filter its own line on a phone', async () => {
  h.client = createMockClient();
  useUI.setState({ activeSessionId: 'ses-acme' });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <FindingsPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const filter = await screen.findByPlaceholderText('Filter findings...');
  expect(filter).toHaveClass('phone:basis-full');
  expect(filter.parentElement).toHaveClass('phone:flex-wrap');
  expect(filter.parentElement).toContainElement(screen.getByRole('button', { name: 'Retest All' }));
});
