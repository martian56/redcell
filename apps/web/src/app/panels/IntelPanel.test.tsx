import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import type { IntelEntity, IntelRelation } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeSessionId: 'ses-1' as string | null };
  const data = { entities: [] as IntelEntity[], relations: [] as IntelRelation[] };
  const api = { intel: { get: async () => data } };
  return { ui, data, api };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { IntelPanel } from './IntelPanel';

const Where = () => <div data-testid="where">{useLocation().search}</div>;
const where = () => new URLSearchParams(screen.getByTestId('where').textContent ?? '');
const findCard = (value: string) => screen.findByText(value, { selector: '[data-tip]' });
const getCard = (value: string) => screen.getByText(value, { selector: '[data-tip]' });
const queryCard = (value: string) => screen.queryByText(value, { selector: '[data-tip]' });
const groupCount = (type: string) => screen.getByText(type, { selector: 'span.uppercase' }).nextElementSibling;

const entity = (id: string, over: Partial<IntelEntity> = {}): IntelEntity => ({
  id,
  type: 'email',
  value: `val-${id}`,
  label: '',
  source: '',
  meta: {},
  createdAt: '2026-12-01T09:00:00Z',
  ...over,
});

function renderPanel(search = '') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/sessions/ses-1${search}`]}>
        <IntelPanel />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function copyButton() {
  h.data.entities = [entity('e-1', { type: 'email', value: 'jane@example.com', source: 'hunter.io' })];
  h.data.relations = [];
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  renderPanel();
  return { writeText, button: await screen.findByRole('button', { name: 'Copy jane@example.com' }) };
}

beforeEach(() => {
  h.ui.activeSessionId = 'ses-1';
  h.data.entities = [
    entity('e-person', { type: 'person', value: 'Jane Roe', label: 'Chief Technology Officer', source: 'linkedin' }),
    entity('e-email-1', { type: 'email', value: 'jane.roe@acme-corp.io', label: 'primary contact', source: 'hunter.io' }),
    entity('e-email-2', { type: 'email', value: 'ops@acme-corp.io', label: 'shared mailbox', source: 'whois' }),
    entity('e-domain', { type: 'domain', value: 'acme-corp.io', label: 'corporate site', source: 'crt.sh' }),
  ];
  h.data.relations = [
    { fromId: 'e-email-1', toId: 'e-person', label: 'owned by' },
    { fromId: 'e-email-1', toId: 'e-domain', label: 'belongs to' },
  ];
});

describe('IntelPanel', () => {
  it('copies the full value of an entry', async () => {
    const { writeText, button } = await copyButton();
    fireEvent.click(button);
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('jane@example.com'));
  });

  it('keeps the check for the full time after a second copy', async () => {
    const { button } = await copyButton();
    const check = () => button.querySelector('.text-accent');
    vi.useFakeTimers();
    try {
      await act(async () => { fireEvent.click(button); });
      await act(() => vi.advanceTimersByTimeAsync(1400));
      await act(async () => { fireEvent.click(button); });
      await act(() => vi.advanceTimersByTimeAsync(200));
      expect(check()).not.toBeNull();
      await act(() => vi.advanceTimersByTimeAsync(1400));
      expect(check()).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('announces that the value was copied', async () => {
    const { button } = await copyButton();
    fireEvent.click(button);
    await waitFor(() => expect(button.getAttribute('aria-label')).toBe('Copied jane@example.com'));
  });

  it('filters by value, label, and source ignoring case and whitespace', async () => {
    renderPanel();
    await findCard('jane.roe@acme-corp.io');

    const input = screen.getByPlaceholderText('Filter intel...');

    fireEvent.change(input, { target: { value: '  OPS@ACME ' } });
    expect(getCard('ops@acme-corp.io')).toBeInTheDocument();
    expect(queryCard('jane.roe@acme-corp.io')).not.toBeInTheDocument();
    expect(queryCard('Jane Roe')).not.toBeInTheDocument();
    expect(screen.queryByText('person')).not.toBeInTheDocument();
    expect(screen.queryByText('domain')).not.toBeInTheDocument();
    expect(groupCount('email')).toHaveTextContent('1');

    fireEvent.change(input, { target: { value: 'CHIEF TECHNOLOGY' } });
    expect(getCard('Jane Roe')).toBeInTheDocument();
    expect(queryCard('ops@acme-corp.io')).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: 'CRT.SH' } });
    expect(getCard('acme-corp.io')).toBeInTheDocument();
    expect(queryCard('Jane Roe')).not.toBeInTheDocument();
  });

  it('filters by type using only present types and updates group counts', async () => {
    renderPanel();
    await findCard('Jane Roe');

    expect(groupCount('email')).toHaveTextContent('2');

    fireEvent.click(screen.getByText('All types', { selector: 'button span' }));
    const listbox = screen.getByRole('listbox');
    expect(within(listbox).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'All types',
      'domain',
      'email',
      'person',
    ]);
    fireEvent.click(within(listbox).getByText('email'));

    expect(getCard('jane.roe@acme-corp.io')).toBeInTheDocument();
    expect(getCard('ops@acme-corp.io')).toBeInTheDocument();
    expect(queryCard('Jane Roe')).not.toBeInTheDocument();
    expect(queryCard('acme-corp.io')).not.toBeInTheDocument();
    expect(groupCount('email')).toHaveTextContent('2');
  });

  it('combines text and type filters and keeps relations to filtered-out entries', async () => {
    renderPanel();
    await findCard('Jane Roe');

    fireEvent.change(screen.getByPlaceholderText('Filter intel...'), { target: { value: 'hunter.io' } });
    fireEvent.click(screen.getByText('All types', { selector: 'button span' }));
    fireEvent.click(within(screen.getByRole('listbox')).getByText('email'));

    expect(getCard('jane.roe@acme-corp.io')).toBeInTheDocument();
    expect(queryCard('ops@acme-corp.io')).not.toBeInTheDocument();
    expect(queryCard('Jane Roe')).not.toBeInTheDocument();
    expect(queryCard('acme-corp.io')).not.toBeInTheDocument();
    expect(groupCount('email')).toHaveTextContent('1');
    expect(screen.getByText('owned by').parentElement).toHaveTextContent('owned by Jane Roe');
    expect(screen.getByText('belongs to').parentElement).toHaveTextContent('belongs to acme-corp.io');
  });

  it('shows the empty message when nothing matches the filter', async () => {
    renderPanel();
    await findCard('Jane Roe');

    fireEvent.change(screen.getByPlaceholderText('Filter intel...'), { target: { value: 'no-such-intel' } });
    expect(screen.getByText('No intel matches the filter.')).toBeInTheDocument();
    expect(screen.queryByText('email')).not.toBeInTheDocument();
    expect(screen.queryByText('person')).not.toBeInTheDocument();
  });

  it('reads intelQuery and intelType from the URL and clears both', async () => {
    renderPanel('?intelType=email&intelQuery=primary');
    const input = await screen.findByPlaceholderText('Filter intel...');
    expect(input).toHaveValue('primary');
    expect(getCard('jane.roe@acme-corp.io')).toBeInTheDocument();
    expect(queryCard('ops@acme-corp.io')).not.toBeInTheDocument();
    expect(queryCard('Jane Roe')).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: '' } });
    await waitFor(() => expect(where().has('intelQuery')).toBe(false));
    expect(getCard('ops@acme-corp.io')).toBeInTheDocument();

    fireEvent.click(screen.getByText('email', { selector: 'button span' }));
    fireEvent.click(within(screen.getByRole('listbox')).getByText('All types'));
    await waitFor(() => expect(where().has('intelType')).toBe(false));
    expect(getCard('Jane Roe')).toBeInTheDocument();
    expect(getCard('acme-corp.io')).toBeInTheDocument();
  });

  it('ignores an intelType URL value that is not present in the data', async () => {
    renderPanel('?intelType=breach');
    await findCard('Jane Roe');
    expect(screen.getByText('All types', { selector: 'button span' })).toBeInTheDocument();
    expect(getCard('jane.roe@acme-corp.io')).toBeInTheDocument();
    expect(screen.queryByText('No intel matches the filter.')).not.toBeInTheDocument();
  });

  it('writes intelQuery and intelType to the URL when filtering', async () => {
    renderPanel();
    await findCard('Jane Roe');

    fireEvent.change(screen.getByPlaceholderText('Filter intel...'), { target: { value: 'acme' } });
    await waitFor(() => expect(where().get('intelQuery')).toBe('acme'));

    fireEvent.click(screen.getByText('All types', { selector: 'button span' }));
    fireEvent.click(within(screen.getByRole('listbox')).getByText('domain'));
    await waitFor(() => expect(where().get('intelType')).toBe('domain'));
    expect(where().get('intelQuery')).toBe('acme');
  });

  it('shows the empty session state without the filter bar when there is no intel', async () => {
    h.data.entities = [];
    h.data.relations = [];
    renderPanel();
    expect(
      await screen.findByText('No intel yet. OSINT runs record people, emails, usernames, orgs, and breaches here.'),
    ).toBeInTheDocument();
    expect(screen.queryByPlaceholderText('Filter intel...')).not.toBeInTheDocument();
  });
});
