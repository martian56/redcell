import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

const h = vi.hoisted(() => ({
  sessions: [
    { id: 's1', name: 'Acme web', client: 'Acme Corp', targets: ['app.acme.io'], status: 'active', runStatus: 'running', kind: 'network', findingsCount: 3, createdAt: '2026-12-01T10:00:00Z' },
    { id: 's4', name: 'Umbrella done', client: 'Umbrella', targets: ['bio.umbrella.test'], status: 'active', runStatus: 'completed', kind: 'network', findingsCount: 8, createdAt: '2026-12-01T09:00:00Z' },
    { id: 's2', name: 'Globex osint', client: 'Globex', targets: ['globex.example'], status: 'archived', kind: 'osint', findingsCount: 0, createdAt: '2026-12-01T08:00:00Z' },
    { id: 's5', name: 'Hooli live', client: 'Hooli', targets: ['hooli.xyz'], status: 'archived', runStatus: 'running', kind: 'network', findingsCount: 8, createdAt: '2026-12-01T07:00:00Z' },
    { id: 's3', name: 'Initech draft', client: 'Initech', targets: ['initech.internal'], status: 'planning', kind: 'general', findingsCount: 1, createdAt: '2026-12-01T06:00:00Z' },
  ],
}));

vi.mock('@/features/hooks', () => ({
  useSessions: () => ({ data: h.sessions, isLoading: false }),
}));
vi.mock('./shared', () => ({
  FilterMenu: ({
    prefix,
    value,
    options,
    onChange,
  }: {
    prefix: string;
    value: string;
    options: { value: string; label: string }[];
    onChange: (v: string) => void;
  }) => (
    <div data-testid="filter" data-value={value}>
      <span>{prefix}</span>
      {options.map((o) => (
        <button key={o.value} type="button" onClick={() => onChange(o.value)}>
          {`${prefix}${o.label}`}
        </button>
      ))}
    </div>
  ),
  SessionRow: ({ s }: { s: { name: string } }) => (
    <tr>
      <td>{s.name}</td>
    </tr>
  ),
}));

import { SessionsPage } from './SessionsPage';

function Where() {
  return <div data-testid="where">{useLocation().search}</div>;
}

function renderPage(url = '/sessions') {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <SessionsPage />
      <Where />
    </MemoryRouter>,
  );
}

const names = () => screen.getAllByRole('cell').map((c) => c.textContent);

describe('SessionsPage', () => {
  it('does not render its own New session button (the header owns it)', () => {
    renderPage();
    expect(screen.queryByRole('button', { name: /new session/i })).toBeNull();
    expect(screen.queryByText(/new session/i)).toBeNull();
  });

  it('keeps the status, type, and sort menus', () => {
    renderPage();
    expect(screen.getAllByTestId('filter')).toHaveLength(3);
    expect(screen.getByText(/^Status:/, { selector: 'span' })).toBeInTheDocument();
    expect(screen.getByText(/^Type:/, { selector: 'span' })).toBeInTheDocument();
    expect(screen.getByText(/^Sort:/, { selector: 'span' })).toBeInTheDocument();
  });

  it('keeps the filters in the URL and reads them back', () => {
    const { unmount } = renderPage();
    expect(screen.getByTestId('where').textContent).toBe('');
    fireEvent.click(screen.getByRole('button', { name: 'Status: Archived' }));
    fireEvent.click(screen.getByRole('button', { name: 'Type: OSINT' }));
    expect(screen.getByTestId('where').textContent).toBe('?status=archived&type=osint');
    expect(names()).toEqual(['Globex osint']);
    fireEvent.click(screen.getByRole('button', { name: 'Status: All' }));
    expect(screen.getByTestId('where').textContent).toBe('?type=osint');
    unmount();

    renderPage('/sessions?status=planning&type=bogus');
    const [status, type] = screen.getAllByTestId('filter');
    expect(status).toHaveAttribute('data-value', 'planning');
    expect(type).toHaveAttribute('data-value', 'all');
    expect(names()).toEqual(['Initech draft']);
  });

  it('lists a session as active only while it has a live run', () => {
    renderPage('/sessions?status=active');
    expect(names()).toEqual(['Acme web', 'Hooli live']);
    fireEvent.click(screen.getByRole('button', { name: 'Status: Idle' }));
    expect(names()).toEqual(['Umbrella done']);
    fireEvent.click(screen.getByRole('button', { name: 'Status: Archived' }));
    expect(names()).toEqual(['Globex osint']);
  });

  it('filters by name, client, and targets and reads ?q= from the URL', () => {
    const { unmount } = renderPage();
    const input = screen.getByLabelText('Filter sessions');
    expect(input).toHaveAttribute('placeholder', 'Filter sessions');
    fireEvent.change(input, { target: { value: 'corp' } });
    expect(names()).toEqual(['Acme web']);

    fireEvent.change(input, { target: { value: 'hooli.xyz' } });
    expect(names()).toEqual(['Hooli live']);
    unmount();

    renderPage('/sessions?q=umbrella');
    expect(screen.getByLabelText('Filter sessions')).toHaveValue('umbrella');
    expect(names()).toEqual(['Umbrella done']);
  });

  it('sorts by default, name, or most findings without mutating the data', () => {
    const original = h.sessions;
    h.sessions = Object.freeze([
      { id: 'a', name: 'Zeta api', status: 'active', runStatus: 'running', kind: 'network', findingsCount: 2, createdAt: '2026-12-01T01:00:00Z', lastActiveAt: '2026-12-01T05:00:00Z' },
      { id: 'b', name: 'alpha web', status: 'active', runStatus: 'running', kind: 'network', findingsCount: 9, createdAt: '2026-12-01T02:00:00Z', lastActiveAt: '2026-12-01T07:00:00Z' },
      { id: 'c', name: 'Alpha web', status: 'active', runStatus: 'running', kind: 'network', findingsCount: 9, createdAt: '2026-12-01T03:00:00Z', lastActiveAt: '2026-12-01T09:00:00Z' },
      { id: 'd', name: 'Middle box', status: 'active', runStatus: 'running', kind: 'network', findingsCount: 0, createdAt: '2026-12-01T04:00:00Z', lastActiveAt: '2026-12-01T11:00:00Z' },
    ]) as unknown as typeof h.sessions;
    const before = h.sessions.map((s) => s.id);
    try {
      renderPage();
      const sort = () => screen.getAllByTestId('filter')[2];
      expect(sort()).toHaveAttribute('data-value', 'default');
      expect(names()).toEqual(['Middle box', 'Alpha web', 'alpha web', 'Zeta api']);

      fireEvent.click(screen.getByRole('button', { name: 'Sort: Name' }));
      expect(screen.getByTestId('where').textContent).toBe('?sort=name');
      expect(names()).toEqual(['Alpha web', 'alpha web', 'Middle box', 'Zeta api']);

      fireEvent.click(screen.getByRole('button', { name: 'Sort: Most findings' }));
      expect(screen.getByTestId('where').textContent).toBe('?sort=findings');
      expect(names()).toEqual(['Alpha web', 'alpha web', 'Zeta api', 'Middle box']);

      fireEvent.click(screen.getByRole('button', { name: 'Sort: Default' }));
      expect(screen.getByTestId('where').textContent).toBe('');
      expect(names()).toEqual(['Middle box', 'Alpha web', 'alpha web', 'Zeta api']);

      expect(h.sessions.map((s) => s.id)).toEqual(before);
    } finally {
      h.sessions = original;
    }
  });

  it('reads sort from the URL on load and ignores unknown values', () => {
    const { unmount } = renderPage('/sessions?sort=name');
    expect(screen.getAllByTestId('filter')[2]).toHaveAttribute('data-value', 'name');
    expect(names()).toEqual(['Acme web', 'Globex osint', 'Hooli live', 'Initech draft', 'Umbrella done']);
    unmount();

    const r2 = renderPage('/sessions?sort=findings');
    expect(screen.getAllByTestId('filter')[2]).toHaveAttribute('data-value', 'findings');
    expect(names()).toEqual(['Umbrella done', 'Hooli live', 'Acme web', 'Initech draft', 'Globex osint']);
    r2.unmount();

    renderPage('/sessions?sort=bogus');
    expect(screen.getAllByTestId('filter')[2]).toHaveAttribute('data-value', 'default');
    expect(names()).toEqual(['Acme web', 'Umbrella done', 'Globex osint', 'Hooli live', 'Initech draft']);
  });

  it('shows Clear filters when filters hide every session and clears them from the URL', async () => {
    const { unmount } = renderPage('/sessions?status=archived&type=code');
    expect(screen.getByText('No sessions match.')).toBeInTheDocument();
    const clear = screen.getByRole('button', { name: 'Clear filters' });
    expect(clear).toHaveClass('btn', 'sm', 'phone:min-h-[var(--rc-tap-min)]!');
    fireEvent.click(clear);
    expect(screen.getByTestId('where').textContent).toBe('');
    const [status, type] = screen.getAllByTestId('filter');
    expect(status).toHaveAttribute('data-value', 'all');
    expect(type).toHaveAttribute('data-value', 'all');
    expect(names()).toHaveLength(5);
    expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull();
    unmount();

    const r2 = renderPage('/sessions?type=code');
    expect(screen.getByText('No sessions match.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(screen.getByTestId('where').textContent).toBe('');
    expect(names()).toHaveLength(5);
    r2.unmount();

    renderPage('/sessions?status=archived&q=nomatch');
    expect(screen.getByText('No sessions match.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(screen.getByLabelText('Filter sessions')).toHaveValue('');
    expect(names()).toHaveLength(5);
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe(''));
  });

  it('does not show Clear filters when there are no sessions', () => {
    const original = h.sessions;
    h.sessions = [];
    try {
      const { unmount } = renderPage('/sessions');
      expect(screen.getByText('No sessions match.')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull();
      unmount();

      renderPage('/sessions?status=archived');
      expect(screen.getByText('No sessions match.')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull();
    } finally {
      h.sessions = original;
    }
  });
});
