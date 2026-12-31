import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { CoverageHostEntry, Finding, Host, LootItem } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = {
    activeSessionId: 'ses-1' as string | null,
    selection: null as { type: 'finding'; id: string } | null,
    select: (s: { type: 'finding'; id: string } | null) => {
      ui.selection = s;
    },
  };
  const data = {
    hosts: [] as Host[],
    findings: [] as Finding[],
    loot: [] as LootItem[],
    coverage: [] as CoverageHostEntry[],
  };
  const api = {
    attackSurface: { hosts: async () => data.hosts },
    findings: { list: async () => data.findings },
    loot: { list: async () => data.loot },
    coverage: { hosts: async () => data.coverage },
  };
  return { ui, data, api };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { AttackSurfacePanel } from './AttackSurfacePanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AttackSurfacePanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const finding = (id: string, title: string, location: string): Finding => ({
  id, sessionId: 'ses-1', title, severity: 'high', cvss: 7.5, location, status: 'candidate', createdAt: '2026-12-01T09:00:00Z',
});

beforeEach(() => {
  h.ui.selection = null;
  h.data.hosts = [
    {
      id: 'h1', sessionId: 'ses-1', host: 'app.acme-corp.io', ip: '203.0.113.24',
      ports: [{ port: 443, service: 'https', version: 'nginx 1.25.3' }, { port: 8443, service: 'https-alt' }],
      tech: ['nginx', 'React'], source: 'nmap',
    },
    { id: 'h2', sessionId: 'ses-1', host: 'api.acme-corp.io', ports: [], tech: [], source: 'subfinder' },
    { id: 'h3', sessionId: 'ses-1', host: 'admin.acme-corp.io', ports: [], tech: [], source: 'subfinder' },
  ];
  h.data.findings = [
    finding('f1', 'SQL injection in search', 'https://app.acme-corp.io/search?q=1'),
    finding('f2', 'Open redirect', 'https://api.acme-corp.io/oauth'),
  ];
  h.data.loot = [];
  h.data.coverage = [{ hostId: 'h1', host: 'app.acme-corp.io', tools: ['sqlmap'], hits: 4, tested: true }];
});

function rowFor(name: string) {
  return screen.getByText(name).closest('tr') as HTMLElement;
}

describe('AttackSurfacePanel', () => {
  it('offers a source filter built from the data', async () => {
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    fireEvent.click(screen.getByText('All sources'));
    const list = screen.getByRole('listbox');
    expect(within(list).getAllByRole('button').map((b) => b.textContent)).toEqual(['All sources', 'nmap', 'subfinder']);
    fireEvent.click(within(list).getByText('subfinder'));
    expect(screen.queryByText('app.acme-corp.io')).not.toBeInTheDocument();
    expect(screen.getByText('api.acme-corp.io')).toBeInTheDocument();
    expect(screen.getByText('admin.acme-corp.io')).toBeInTheDocument();
  });

  it('hides the source filter when every host has the same source', async () => {
    h.data.hosts = h.data.hosts.map((x) => ({ ...x, source: 'nmap' }));
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    expect(screen.queryByText('All sources')).not.toBeInTheDocument();
  });

  it('filters hosts by text', async () => {
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    fireEvent.change(screen.getByLabelText('Filter hosts'), { target: { value: 'admin' } });
    expect(screen.getByText('admin.acme-corp.io')).toBeInTheDocument();
    expect(screen.queryByText('api.acme-corp.io')).not.toBeInTheDocument();
  });

  it('opens a host detail with ports, coverage and matched findings', async () => {
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    fireEvent.click(rowFor('app.acme-corp.io'));

    const ports = screen.getByRole('table', { name: 'Ports' });
    expect(within(ports).getByText('443')).toBeInTheDocument();
    expect(within(ports).getByText('https-alt')).toBeInTheDocument();
    expect(within(ports).getByText('nginx 1.25.3')).toBeInTheDocument();

    const found = await screen.findByRole('table', { name: 'Findings on this host' });
    expect(within(found).getByText('SQL injection in search')).toBeInTheDocument();
    expect(within(found).queryByText('Open redirect')).not.toBeInTheDocument();

    expect(await screen.findByText('Tested')).toBeInTheDocument();
    expect(screen.getByText('sqlmap')).toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Loot from this host' })).not.toBeInTheDocument();
  });

  it('omits sections the host has no data for', async () => {
    renderPanel();
    await screen.findByText('admin.acme-corp.io');
    fireEvent.click(rowFor('admin.acme-corp.io'));
    expect(screen.getByRole('button', { name: 'Hosts' })).toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Ports' })).not.toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Findings on this host' })).not.toBeInTheDocument();
    expect(screen.queryByText('Coverage')).not.toBeInTheDocument();
  });

  it('selects a matched finding when clicked', async () => {
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    fireEvent.click(rowFor('app.acme-corp.io'));
    fireEvent.click(await screen.findByText('SQL injection in search'));
    expect(h.ui.selection).toEqual({ type: 'finding', id: 'f1' });
  });

  it('opens with Enter, returns with Escape and the back control, and restores focus', async () => {
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    const row = rowFor('app.acme-corp.io');
    expect(row).toHaveAttribute('tabindex', '0');
    row.focus();
    fireEvent.keyDown(row, { key: 'Enter' });

    const back = screen.getByRole('button', { name: 'Hosts' });
    expect(back).toHaveFocus();
    fireEvent.keyDown(back, { key: 'Escape' });
    expect(screen.queryByRole('button', { name: 'Hosts' })).not.toBeInTheDocument();
    expect(rowFor('app.acme-corp.io')).toHaveFocus();

    fireEvent.keyDown(rowFor('api.acme-corp.io'), { key: 'Enter' });
    fireEvent.click(screen.getByRole('button', { name: 'Hosts' }));
    expect(rowFor('api.acme-corp.io')).toHaveFocus();
  });

  it('shows the matching host count before and after filtering', async () => {
    renderPanel();
    await screen.findByText('app.acme-corp.io');
    expect(within(screen.getByRole('status')).getByText('3')).toHaveAttribute('aria-hidden', 'true');
    expect(within(screen.getByRole('status')).getByText('3 hosts')).toHaveClass('sr-only');
    fireEvent.change(screen.getByLabelText('Filter hosts'), { target: { value: 'api' } });
    expect(within(screen.getByRole('status')).getByText('1 of 3')).toHaveAttribute('aria-hidden', 'true');
    expect(within(screen.getByRole('status')).getByText('1 of 3 hosts')).toHaveClass('sr-only');
  });
});
