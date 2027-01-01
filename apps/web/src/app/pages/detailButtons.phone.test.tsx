import type { ReactElement } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { Button } from '@/components/ui/primitives';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { ProxyDetailPage } from './ProxyDetailPage';
import { ServerDetailPage } from './ServerDetailPage';
import { VpnDetailPage } from './VpnDetailPage';

function renderDetail(page: ReactElement, id: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/${id}`]}>
        <Routes>
          <Route path="/:id" element={page} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('detail page buttons on a phone', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it('gives the shared Button a 44 px minimum height on phones without changing desktop height', () => {
    render(<Button>Action</Button>);
    const button = screen.getByRole('button', { name: 'Action' });
    expect(button).toHaveClass('h-8');
    expect(button).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
  });

  it.each([
    ['server', <ServerDetailPage />, 'srv-1', 'Test connection'],
    ['proxy', <ProxyDetailPage />, 'px-1', 'Test proxy'],
    ['VPN', <VpnDetailPage />, 'vpn-1', 'Test connection'],
  ])('gives Edit, Test, Delete, Save and Cancel phone tap targets on the %s detail page', async (_name, page, id, testLabel) => {
    renderDetail(page, id);

    const edit = await screen.findByRole('button', { name: 'Edit' });
    const testBtn = screen.getByRole('button', { name: testLabel });
    const delBtn = screen.getByRole('button', { name: 'Delete' });

    expect(edit).toHaveClass(
      'phone:inline-flex',
      'phone:min-h-[var(--rc-tap-min)]',
      'phone:min-w-[var(--rc-tap-min)]',
      'phone:items-center',
      'phone:justify-center',
    );
    expect(testBtn).toHaveClass('h-8', 'phone:min-h-[var(--rc-tap-min)]');
    expect(delBtn).toHaveClass('h-8', 'phone:min-h-[var(--rc-tap-min)]');

    fireEvent.click(edit);

    const save = await screen.findByRole('button', { name: 'Save' });
    const cancel = screen.getByRole('button', { name: 'Cancel' });
    expect(save).toHaveClass('h-8', 'phone:min-h-[var(--rc-tap-min)]');
    expect(cancel).toHaveClass('h-8', 'phone:min-h-[var(--rc-tap-min)]');
  });
});
