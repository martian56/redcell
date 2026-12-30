import type { ReactElement } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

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

describe('long values on the detail pages', () => {
  beforeEach(() => {
    h.client = createMockClient();
  });

  it.each([
    ['proxy URL', <ProxyDetailPage />, 'px-1', 'URL', 'http://eu1.proxy.pool:8080'],
    ['VPN endpoint', <VpnDetailPage />, 'vpn-1', 'Endpoint', 'edge-eu-free-1.hackthebox.eu:1337'],
    ['server host', <ServerDetailPage />, 'srv-1', 'Host', 'ops1.redcell.sh'],
  ])('wraps the %s inside its own column', async (_name, page, id, label, value) => {
    renderDetail(page, id);
    const shown = await screen.findByText(value, { selector: 'span.text-text' });
    expect(shown.previousElementSibling).toHaveTextContent(label);
    expect(shown).toHaveClass('break-words');
    expect(shown.parentElement).toHaveClass('min-w-0');
  });
});
