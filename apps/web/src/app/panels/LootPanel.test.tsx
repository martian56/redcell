import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import type { LootItem } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeSessionId: 'ses-1' as string | null };
  const data = { loot: [] as LootItem[] };
  const api = { loot: { list: async () => data.loot } };
  return { ui, data, api };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { LootPanel } from './LootPanel';

const Where = () => <div data-testid="where">{useLocation().search}</div>;
const where = () => new URLSearchParams(screen.getByTestId('where').textContent ?? '');

const item = (id: string, over: Partial<LootItem> = {}): LootItem => ({
  id,
  sessionId: 'ses-1',
  kind: 'credential',
  label: `item-${id}`,
  value: `val-${id}`,
  source: `src-${id}`,
  ts: '2026-12-30T10:00:00Z',
  ...over,
});

function renderPanel(search = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/sessions/ses-1${search}`]}>
        <LootPanel />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.ui.activeSessionId = 'ses-1';
  h.data.loot = [
    item('1', { kind: 'credential', label: 'admin@acme-corp.io', value: 'TOPSECRET-PASS-999', source: 'users_dump.csv' }),
    item('2', { kind: 'token', label: 'forged JWT', value: 'SECRET-TOKEN-XYZ', source: '/oauth/token' }),
    item('3', { kind: 'credential', label: 'svc_backup', value: 'BACKUP-SECRET-777', source: '/oauth/token' }),
  ];
});

describe('LootPanel', () => {
  it.each(['credential', 'token', 'hash', 'key', 'file', 'other'] as const)(
    'gives loot of kind %s a color and a filter option',
    async (kind) => {
      h.data.loot = [
        item('a', { kind, label: 'wanted' }),
        item('b', { kind: kind === 'file' ? 'hash' : 'file', label: 'unwanted' }),
      ];
      renderPanel();
      const row = (await screen.findByText('wanted')).closest('tr')!;
      expect(within(row).getByText(kind).style.color).toMatch(/^var\(--color-[a-z]+\)$/);

      fireEvent.click(screen.getByRole('button', { name: /Kind|All kinds/ }));
      fireEvent.click(within(screen.getByRole('listbox')).getByRole('button', { name: kind }));
      expect(screen.getByText('wanted')).toBeInTheDocument();
      expect(screen.queryByText('unwanted')).not.toBeInTheDocument();
      expect(where().get('lootKind')).toBe(kind);
    },
  );

  it('filters loot by source so only matching rows remain', async () => {
    h.data.loot = [
      item('a', { label: 'first account', source: 'host-alpha' }),
      item('b', { label: 'second account', source: 'host-beta' }),
    ];
    renderPanel();
    await screen.findByText('first account');

    fireEvent.change(screen.getByLabelText('Filter loot...'), { target: { value: 'host-alpha' } });

    expect(screen.getByText('first account')).toBeInTheDocument();
    expect(screen.queryByText('second account')).not.toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('matches label and source case-insensitively and trims whitespace', async () => {
    renderPanel();
    await screen.findByText('admin@acme-corp.io');

    const input = screen.getByPlaceholderText('Filter loot...');
    fireEvent.change(input, { target: { value: '  FORGED jwt ' } });
    expect(screen.getByText('forged JWT')).toBeInTheDocument();
    expect(screen.queryByText('admin@acme-corp.io')).not.toBeInTheDocument();
    expect(screen.queryByText('svc_backup')).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'USERS_DUMP' } });
    expect(screen.getByText('admin@acme-corp.io')).toBeInTheDocument();
    expect(screen.queryByText('forged JWT')).not.toBeInTheDocument();
  });

  it('never matches against loot values', async () => {
    renderPanel();
    await screen.findByText('admin@acme-corp.io');

    fireEvent.change(screen.getByLabelText('Filter loot...'), { target: { value: 'TOPSECRET-PASS-999' } });
    expect(screen.queryByText('admin@acme-corp.io')).not.toBeInTheDocument();
    expect(screen.queryByText('forged JWT')).not.toBeInTheDocument();
    expect(screen.getByText('No loot matches the filter.')).toBeInTheDocument();
  });

  it('combines text filter with the kind filter', async () => {
    renderPanel();
    await screen.findByText('svc_backup');

    fireEvent.change(screen.getByLabelText('Filter loot...'), { target: { value: 'oauth' } });
    expect(screen.getByText('forged JWT')).toBeInTheDocument();
    expect(screen.getByText('svc_backup')).toBeInTheDocument();
    expect(screen.queryByText('admin@acme-corp.io')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('All kinds', { selector: 'button span' }));
    fireEvent.click(within(screen.getByRole('listbox')).getByText('token'));

    expect(screen.getByText('forged JWT')).toBeInTheDocument();
    expect(screen.queryByText('svc_backup')).not.toBeInTheDocument();
  });

  it('reads and updates lootQuery in the URL', async () => {
    renderPanel('?lootKind=credential&lootQuery=backup');
    const input = await screen.findByLabelText('Filter loot...');
    expect(input).toHaveValue('backup');
    expect(screen.getByText('svc_backup')).toBeInTheDocument();
    expect(screen.queryByText('admin@acme-corp.io')).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'dump' } });
    await waitFor(() => expect(where().get('lootQuery')).toBe('dump'));
    expect(where().get('lootKind')).toBe('credential');
    expect(screen.getByText('admin@acme-corp.io')).toBeInTheDocument();
    expect(screen.queryByText('svc_backup')).not.toBeInTheDocument();
  });

  it('shows the exact empty message when no items match', async () => {
    renderPanel();
    await screen.findByText('admin@acme-corp.io');

    fireEvent.change(screen.getByLabelText('Filter loot...'), { target: { value: 'does-not-exist' } });
    expect(screen.getByText('No loot matches the filter.')).toBeInTheDocument();
  });
});
