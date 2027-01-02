import type { ReactElement } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { ProxiesPage } from './ProxiesPage';
import { ServersPage } from './ServersPage';
import { VpnPage } from './VpnPage';

function renderPage(el: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{el}</MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
});

describe('infrastructure pages loading state', () => {
  it('shows a loading message on ServersPage instead of the empty state', () => {
    vi.spyOn(h.client.servers, 'list').mockReturnValue(new Promise(() => undefined));
    renderPage(<ServersPage />);
    expect(screen.getByText('Loading servers…')).toBeInTheDocument();
    expect(screen.queryByText(/No servers yet/)).toBeNull();
  });

  it('shows a loading message on ProxiesPage instead of the empty state', () => {
    vi.spyOn(h.client.proxies, 'list').mockReturnValue(new Promise(() => undefined));
    renderPage(<ProxiesPage />);
    expect(screen.getByText('Loading proxies…')).toBeInTheDocument();
    expect(screen.queryByText(/No proxies yet/)).toBeNull();
  });

  it('shows a loading message on VpnPage instead of the empty state', () => {
    vi.spyOn(h.client.vpn, 'list').mockReturnValue(new Promise(() => undefined));
    renderPage(<VpnPage />);
    expect(screen.getByText('Loading VPN profiles…')).toBeInTheDocument();
    expect(screen.queryByText(/No VPN profiles yet/)).toBeNull();
  });
});
