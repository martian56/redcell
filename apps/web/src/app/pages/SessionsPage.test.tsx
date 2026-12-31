import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

const h = vi.hoisted(() => ({
  sessions: [
    { id: 's1', name: 'Acme web', client: 'Acme Corp', targets: ['app.acme.io'], status: 'active', runStatus: 'running', kind: 'network' },
    { id: 's4', name: 'Umbrella done', client: 'Umbrella', targets: ['bio.umbrella.test'], status: 'active', runStatus: 'completed', kind: 'network' },
    { id: 's2', name: 'Globex osint', client: 'Globex', targets: ['globex.example'], status: 'archived', kind: 'osint' },
    { id: 's5', name: 'Hooli live', client: 'Hooli', targets: ['hooli.xyz'], status: 'archived', runStatus: 'running', kind: 'network' },
    { id: 's3', name: 'Initech draft', client: 'Initech', targets: ['initech.internal'], status: 'planning', kind: 'general' },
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

  it('keeps the status and type filters', () => {
    renderPage();
    expect(screen.getAllByTestId('filter')).toHaveLength(2);
    expect(screen.getByText(/^Status:/, { selector: 'span' })).toBeInTheDocument();
    expect(screen.getByText(/^Type:/, { selector: 'span' })).toBeInTheDocument();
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
});
