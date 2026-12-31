import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { LootItem, ProxyEntry } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeSessionId: 'ses-1' };
  const entry = (id: string, method: string, url: string, status = 200): ProxyEntry => ({
    id, method, url, status, length: '120', ts: '2026-12-01T09:00:00Z',
  });
  const loot = (id: string, kind: LootItem['kind'], label: string, value: string): LootItem => ({
    id, sessionId: 'ses-1', kind, label, value, source: 'proxy', ts: '2026-12-01T09:00:00Z',
  });
  const api = {
    proxy: {
      history: async () => [
        entry('1', 'GET', 'http://localhost:8081/rest/products', 200),
        entry('2', 'POST', 'http://localhost:8081/rest/user/login', 500),
        entry('3', 'OPTIONS', 'http://localhost:8081/rest/user/whoami', 0),
      ],
    },
    findings: { list: async () => [] },
    loot: {
      list: async () => [
        loot('1', 'token', 'Session token', 'token-value'),
      ],
    },
  };
  return { ui, api };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { ProxyPanel } from './ProxyPanel';
import { LootPanel } from './LootPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ProxyPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function renderLootPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <LootPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function pickMethod(label: string) {
  fireEvent.click(screen.getByText(/^(All methods|GET|POST|PUT|PATCH|DELETE|Other)$/, { selector: 'span' }));
  fireEvent.click(within(screen.getByRole('listbox')).getByText(label));
}

function pickStatus(label: string) {
  fireEvent.click(screen.getByText(/^(All statuses|2xx|3xx|4xx|5xx|No status)$/, { selector: 'span' }));
  fireEvent.click(within(screen.getByRole('listbox')).getByText(label));
}

describe('ProxyPanel filters', () => {
  it('filters by method', async () => {
    renderPanel();
    await screen.findByText('http://localhost:8081/rest/products');
    pickMethod('POST');
    expect(screen.getByText('http://localhost:8081/rest/user/login')).toBeInTheDocument();
    expect(screen.queryByText('http://localhost:8081/rest/products')).not.toBeInTheDocument();
    pickMethod('Other');
    expect(screen.getByText('http://localhost:8081/rest/user/whoami')).toBeInTheDocument();
    expect(screen.queryByText('http://localhost:8081/rest/user/login')).not.toBeInTheDocument();
  });

  it('filters by url text and shows an empty state when nothing matches', async () => {
    renderPanel();
    await screen.findByText('http://localhost:8081/rest/products');
    expect(within(screen.getByRole('status')).getByText('3')).toHaveAttribute('aria-hidden', 'true');
    expect(within(screen.getByRole('status')).getByText('3 requests')).toHaveClass('sr-only');
    const input = screen.getByLabelText('Filter by URL');
    fireEvent.change(input, { target: { value: 'user' } });
    expect(within(screen.getByRole('status')).getByText('2 of 3')).toHaveAttribute('aria-hidden', 'true');
    expect(within(screen.getByRole('status')).getByText('2 of 3 requests')).toHaveClass('sr-only');
    expect(screen.queryByText('http://localhost:8081/rest/products')).not.toBeInTheDocument();
    expect(screen.getByText('http://localhost:8081/rest/user/login')).toBeInTheDocument();
    fireEvent.change(input, { target: { value: 'nothing-here' } });
    expect(within(screen.getByRole('status')).getByText('0 of 3')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByText('No requests match the filter.')).toBeInTheDocument();
  });

  it('filters by response status', async () => {
    renderPanel();
    await screen.findByText('http://localhost:8081/rest/products');
    pickStatus('5xx');
    expect(screen.getByText('http://localhost:8081/rest/user/login')).toBeInTheDocument();
    expect(screen.queryByText('http://localhost:8081/rest/products')).not.toBeInTheDocument();
    expect(screen.queryByText('http://localhost:8081/rest/user/whoami')).not.toBeInTheDocument();

    pickStatus('No status');
    expect(screen.getByText('http://localhost:8081/rest/user/whoami')).toBeInTheDocument();
    expect(screen.queryByText('http://localhost:8081/rest/user/login')).not.toBeInTheDocument();
  });

  it('counts the rows left by the status, method and url filters together', async () => {
    renderPanel();
    await screen.findByText('http://localhost:8081/rest/products');
    pickStatus('5xx');
    expect(within(screen.getByRole('status')).getByText('1 of 3')).toHaveAttribute('aria-hidden', 'true');
    expect(within(screen.getByRole('status')).getByText('1 of 3 requests')).toHaveClass('sr-only');

    fireEvent.change(screen.getByLabelText('Filter by URL'), { target: { value: 'user' } });
    expect(within(screen.getByRole('status')).getByText('1 of 3')).toHaveAttribute('aria-hidden', 'true');

    pickMethod('GET');
    expect(within(screen.getByRole('status')).getByText('0 of 3')).toHaveAttribute('aria-hidden', 'true');
  });
});

describe('ProxyPanel rows', () => {
  it('open and close with the keyboard', async () => {
    renderPanel();
    const row = (await screen.findByText('http://localhost:8081/rest/products')).closest('tr')!;
    expect(row).toHaveAttribute('tabindex', '0');
    expect(row).toHaveAttribute('aria-expanded', 'false');
    fireEvent.keyDown(row, { key: 'Enter' });
    expect(row).toHaveAttribute('aria-expanded', 'true');
    fireEvent.keyDown(row, { key: ' ' });
    expect(row).toHaveAttribute('aria-expanded', 'false');
  });

  it('shows the exact time on hover', async () => {
    renderPanel();
    const row = (await screen.findByText('http://localhost:8081/rest/products')).closest('tr')!;
    const when = within(row).getByText(/ago$|^just now$/, { selector: 'td[data-label="When"]' });
    expect(when).toHaveAttribute('data-tip', new Date('2026-12-01T09:00:00Z').toLocaleString());
  });
});

describe('LootPanel rows', () => {
  it('shows the exact time on hover', async () => {
    renderLootPanel();
    const row = (await screen.findByText('Session token')).closest('tr')!;
    const when = within(row).getByText(/ago$|^just now$/, { selector: 'td[data-label="When"]' });
    expect(when).toHaveAttribute('data-tip', new Date('2026-12-01T09:00:00Z').toLocaleString());
  });
});
