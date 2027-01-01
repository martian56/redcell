import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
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
import { useToasts } from '@/components/ui/toast';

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
  const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');

  afterEach(() => {
    vi.restoreAllMocks();
    if (originalClipboard) {
      Object.defineProperty(navigator, 'clipboard', originalClipboard);
    } else {
      Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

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

  it('copies a captured HTTP request as curl and hides the button for non-HTTP rows', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    vi.spyOn(h.api.proxy, 'history').mockResolvedValue([
      {
        id: '10',
        method: 'POST',
        url: 'http://localhost:8081/rest/user/login',
        status: 200,
        length: '120',
        ts: '2026-12-01T09:00:00Z',
        requestHeaders: 'Host: localhost:8081\nContent-Length: 16\nContent-Type: application/json\nX-Test: 1',
        requestBody: '{"user":"o\'brien"}',
      },
      {
        id: '11',
        method: 'NMAP_SCAN',
        url: '10.0.0.5',
        status: 0,
        length: '0',
        ts: '2026-12-01T09:01:00Z',
      },
    ]);

    renderPanel();
    const postRow = (await screen.findByText('http://localhost:8081/rest/user/login')).closest('tr')!;
    fireEvent.click(postRow);
    const copyBtn = await screen.findByRole('button', { name: 'Copy as curl' });
    expect(copyBtn).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
    fireEvent.click(copyBtn);
    await screen.findByRole('button', { name: 'Copied' });
    expect(writeText).toHaveBeenCalledWith(
      "curl -X 'POST' -H 'Content-Type: application/json' -H 'X-Test: 1' --data-raw '{\"user\":\"o'\\''brien\"}' 'http://localhost:8081/rest/user/login'",
    );

    const scanRow = screen.getByText('10.0.0.5').closest('tr')!;
    fireEvent.click(scanRow);
    expect(screen.queryByRole('button', { name: 'Copy as curl' })).not.toBeInTheDocument();
  });
});

describe('ProxyPanel copy buttons', () => {
  const writeText = vi.fn();
  const boxes = {
    requestHeaders: 'Host: localhost:8081\r\nContent-Type: application/json',
    requestBody: `{"q":"${'a'.repeat(5000)}"}`,
    responseHeaders: 'Content-Type: text/html\nSet-Cookie: sid=1',
    responseBody: '  <html>\n\t<body></body>\n</html>\n',
  };
  const names = ['request headers', 'request body', 'response headers', 'response body'];

  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    useToasts.setState({ toasts: [] });
    vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { clipboard: { writeText } }));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  async function openRow(detail: Partial<ProxyEntry>) {
    vi.spyOn(h.api.proxy, 'history').mockResolvedValue([
      { id: '1', method: 'POST', url: 'http://localhost:8081/login', status: 200, length: '120', ts: '2026-12-01T09:00:00Z', ...detail },
    ]);
    renderPanel();
    fireEvent.click((await screen.findByText('http://localhost:8081/login')).closest('tr')!);
  }

  const press = (name: string) => act(async () => fireEvent.click(screen.getByRole('button', { name })));

  it('copies the full text of the box it belongs to', async () => {
    await openRow(boxes);
    for (const [i, text] of Object.values(boxes).entries()) {
      const button = screen.getByRole('button', { name: `Copy ${names[i]}` });
      expect(button).toHaveClass('phone:min-h-[var(--rc-tap-min)]', 'phone:min-w-[var(--rc-tap-min)]');
      await press(`Copy ${names[i]}`);
      expect(writeText).toHaveBeenLastCalledWith(text);
    }
    expect(writeText).toHaveBeenCalledTimes(4);
  });

  it('has no button for a box that is not shown', async () => {
    await openRow({ requestHeaders: 'Host: a', requestBody: '', responseBody: null as unknown as string });
    expect(screen.getAllByRole('button', { name: /^Copy (request|response) / })).toHaveLength(1);
  });

  it('shows the check for 1.5 s after the latest click', async () => {
    await openRow({ requestHeaders: 'Host: a' });
    vi.useFakeTimers();
    await press('Copy request headers');
    act(() => vi.advanceTimersByTime(1000));
    await press('Copied request headers');
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.getByRole('button', { name: 'Copied request headers' })).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(600));
    expect(screen.getByRole('button', { name: 'Copy request headers' })).toBeInTheDocument();
  });

  it('says so when the browser refuses', async () => {
    await openRow({ requestHeaders: 'Host: a' });
    await press('Copy request headers');
    writeText.mockRejectedValue(new Error('denied'));
    await press('Copied request headers');
    expect(useToasts.getState().toasts).toMatchObject([{ title: 'Could not copy to clipboard', tone: 'error' }]);
    expect(screen.getByRole('button', { name: 'Copy request headers' })).toBeInTheDocument();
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
