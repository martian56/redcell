import type { ReactNode } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { AttackSurfacePanel } from './AttackSurfacePanel';
import { FindingsPanel } from './FindingsPanel';
import { InterceptionPanel } from './InterceptionPanel';
import { LootPanel } from './LootPanel';
import { ProxyPanel } from './ProxyPanel';

const Where = () => <div data-testid="where">{useLocation().search}</div>;
const where = () => new URLSearchParams(screen.getByTestId('where').textContent!);

function show(panel: ReactNode, search = '') {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/sessions/ses-acme${search}`]}>
        {panel}
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function pick(shown: string, option: string) {
  fireEvent.click(await screen.findByText(shown, { selector: 'button span' }));
  fireEvent.click(within(screen.getByRole('listbox')).getByText(option));
}

beforeEach(() => {
  h.client = createMockClient();
  useUI.setState({ activeSessionId: 'ses-acme', selection: null });
});

it('keeps the finding filters', async () => {
  const view = show(<FindingsPanel />, '?run=run-1');
  await pick('All severities', 'critical');
  await pick('All statuses', 'Verified');
  fireEvent.change(screen.getByPlaceholderText('Filter findings...'), { target: { value: 'sql' } });
  await waitFor(() => expect(where().get('findingQuery')).toBe('sql'));
  expect(Object.fromEntries(where())).toEqual({
    run: 'run-1', findingSeverity: 'critical', findingStatus: 'verified', findingQuery: 'sql',
  });
  const search = screen.getByTestId('where').textContent!;
  view.unmount();
  show(<FindingsPanel />, search);
  expect(await screen.findByPlaceholderText('Filter findings...')).toHaveValue('sql');
  expect(screen.getByText('critical', { selector: 'button span' })).toBeInTheDocument();
  expect(screen.getByText('Verified', { selector: 'button span' })).toBeInTheDocument();
});

it('keeps the proxy filters', async () => {
  show(<ProxyPanel />, '?proxyMethod=POST&proxyQuery=login');
  expect(await screen.findByLabelText('Filter by URL')).toHaveValue('login');
  await pick('POST', 'All methods');
  expect(where().has('proxyMethod')).toBe(false);
});

it('keeps the loot kind', async () => {
  show(<LootPanel />);
  await pick('All kinds', 'token');
  expect(where().get('lootKind')).toBe('token');
});

it('keeps the host filters and ignores a source that is not there', async () => {
  show(<AttackSurfacePanel />, '?hostSource=nothing&hostQuery=acme');
  expect(await screen.findByLabelText('Filter hosts')).toHaveValue('acme');
  expect(screen.queryByText('No hosts match the filter.')).toBeNull();
});

it('can clear a source filter when only one source is left', async () => {
  const [host] = await h.client.attackSurface.hosts('ses-acme');
  vi.spyOn(h.client.attackSurface, 'hosts').mockResolvedValue([
    { ...host!, id: 'a', host: 'scanned.acme.test', source: 'nmap' },
    { ...host!, id: 'b', host: 'other.acme.test', source: '' },
  ]);
  show(<AttackSurfacePanel />, '?hostSource=nmap');
  expect(await screen.findByText('scanned.acme.test')).toBeInTheDocument();
  expect(screen.queryByText('other.acme.test')).toBeNull();
  await pick('nmap', 'All sources');
  expect(screen.getByText('other.acme.test')).toBeInTheDocument();
});

it('keeps the interception tab', async () => {
  show(<InterceptionPanel />, '?interception=rules');
  fireEvent.click(screen.getByRole('button', { name: 'History' }));
  expect(where().get('interception')).toBe('history');
});
