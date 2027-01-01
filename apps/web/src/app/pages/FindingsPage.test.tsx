import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Finding } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const finding = (id: string, title: string, cvss: number) => ({
    id,
    sessionId: 's1',
    title,
    severity: 'high',
    cvss,
    location: '10.0.0.5',
    status: 'candidate',
    createdAt: '2026-12-01T00:00:00Z',
  });
  const findings = [
    { ...finding('find-1', 'SQL injection', 8.8), runId: 'run-7' },
    finding('find-2', 'Weak TLS', 7.1),
    { ...finding('find-3', 'Missing HSTS', 3.7), severity: 'low', status: 'fixed' },
    { ...finding('find-4', 'Server banner', 0.0), severity: 'info', status: 'accepted_risk' },
  ] as Finding[];
  return {
    phone: false,
    toast: vi.fn(),
    api: {
      sessions: { list: vi.fn(async () => [{ id: 's1', name: 'Lab', findingsCount: 4 }]) },
      findings: {
        list: vi.fn(async () => findings),
        setStatus: vi.fn(async (id: string, status: string) => ({ ...findings[0], id, status })),
        create: vi.fn(),
        update: vi.fn(),
        history: vi.fn(async () => []),
      },
    },
  };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));
vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.phone }));

import { FindingsPage } from './FindingsPage';

const original = Element.prototype.scrollIntoView;
const scrollIntoView = vi.fn();

async function openPage(url = '/findings') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <FindingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return (await screen.findAllByText('Weak TLS'))[0]!.closest('[role="button"]') as HTMLElement;
}

const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));

describe('FindingsPage', () => {
  beforeEach(() => {
    h.phone = false;
    scrollIntoView.mockClear();
    Element.prototype.scrollIntoView = scrollIntoView;
  });

  afterEach(() => {
    Element.prototype.scrollIntoView = original;
  });

  it.each([
    ['a tap', (row: HTMLElement) => fireEvent.click(row)],
    ['the Enter key', (row: HTMLElement) => fireEvent.keyDown(row, { key: 'Enter' })],
  ])('brings the details into view on a phone after %s', async (_, choose) => {
    h.phone = true;
    const row = await openPage();
    await nextFrame();
    expect(scrollIntoView).not.toHaveBeenCalled();
    choose(row);
    await nextFrame();
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toHaveClass('detail');
    expect(scrollIntoView.mock.contexts[0]).toHaveTextContent('Weak TLS');
  });

  describe('copying the location', () => {
    const writeText = vi.fn();
    beforeEach(() => {
      writeText.mockReset().mockResolvedValue(undefined);
      h.toast.mockClear();
      vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { clipboard: { writeText } }));
    });
    afterEach(() => vi.unstubAllGlobals());

    it('passes the full location to the clipboard', async () => {
      const long = `https://app.example.com/search?q=${'a'.repeat(300)}&next=%2Fadmin#top`;
      h.api.findings.list.mockResolvedValueOnce([{ ...(await h.api.findings.list())[0]!, location: long }]);
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      const copy = await screen.findByRole('button', { name: 'Copy location' });
      expect(copy).toHaveAttribute('data-tip', 'Copy location');
      expect(copy).toHaveClass('phone:min-h-[var(--rc-tap-min)]', 'phone:min-w-[var(--rc-tap-min)]');
      fireEvent.click(copy);
      expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument();
      expect(writeText).toHaveBeenCalledExactlyOnceWith(long);
      expect(h.toast).not.toHaveBeenCalled();
    });

    it('goes back to the copy icon when the location changes', async () => {
      const finding = (await h.api.findings.list())[0]!;
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      fireEvent.click(await screen.findByRole('button', { name: 'Copy location' }));
      await screen.findByRole('button', { name: 'Copied' });
      h.api.findings.list.mockResolvedValueOnce([{ ...finding, location: '10.0.0.6' }]);
      await act(() => qc.invalidateQueries());
      expect(await screen.findByRole('button', { name: 'Copy location' }, { timeout: 500 })).toBeInTheDocument();
      expect(screen.getAllByText('10.0.0.6').length).toBeGreaterThan(0);
    });

    it('says so when the browser refuses', async () => {
      writeText.mockRejectedValue(new Error('denied'));
      await openPage();
      fireEvent.click(screen.getByRole('button', { name: 'Copy location' }));
      await vi.waitFor(() => expect(h.toast).toHaveBeenCalledWith('Could not copy to clipboard', 'error'));
      expect(screen.queryByRole('button', { name: 'Copied' })).not.toBeInTheDocument();
    });

    it('shows the check for the full time after each copy', async () => {
      await openPage();
      vi.useFakeTimers();
      try {
        const press = (name: string) => act(async () => fireEvent.click(screen.getByRole('button', { name })));
        await press('Copy location');
        act(() => vi.advanceTimersByTime(1000));
        await press('Copied');
        act(() => vi.advanceTimersByTime(1000));
        expect(screen.getByRole('button', { name: 'Copied' })).toBeInTheDocument();
        act(() => vi.advanceTimersByTime(600));
        expect(screen.getByRole('button', { name: 'Copy location' })).toBeInTheDocument();
      } finally {
        vi.useRealTimers();
      }
    });

    it('goes back to the copy icon when a second try fails', async () => {
      await openPage();
      fireEvent.click(screen.getByRole('button', { name: 'Copy location' }));
      const copied = await screen.findByRole('button', { name: 'Copied' });
      writeText.mockRejectedValue(new Error('denied'));
      await act(async () => fireEvent.click(copied));
      expect(h.toast).toHaveBeenCalledWith('Could not copy to clipboard', 'error');
      expect(screen.getByRole('button', { name: 'Copy location' })).toBeInTheDocument();
    });
  });

  it('brings the details into view on a phone when a link names the finding', async () => {
    h.phone = true;
    await openPage('/findings?session=s1&finding=find-2');
    await nextFrame();
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toHaveTextContent('Weak TLS');
  });

  it('does not scroll to a linked finding on a desktop', async () => {
    await openPage('/findings?session=s1&finding=find-2');
    await nextFrame();
    expect(document.querySelector('.detail')).toHaveTextContent('Weak TLS');
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it('does not scroll on a desktop', async () => {
    fireEvent.click(await openPage());
    await nextFrame();
    expect(document.querySelector('.detail')).toHaveTextContent('Weak TLS');
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it('opens New Finding and Edit dialogs and displays Fixed and Accepted Risk labels', async () => {
    await openPage();
    fireEvent.click(screen.getByRole('button', { name: 'New Finding' }));
    expect(await screen.findByRole('dialog', { name: 'New finding' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(await screen.findByRole('dialog', { name: 'Edit finding' })).toBeInTheDocument();
    expect(screen.getByLabelText('Title')).toHaveValue('SQL injection');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

    fireEvent.click((await screen.findByText('Server banner')).closest('[role="button"]') as HTMLElement);
    expect(document.querySelector('.detail')).toHaveTextContent('Accepted Risk');
    fireEvent.click((await screen.findByText('Missing HSTS')).closest('[role="button"]') as HTMLElement);
    expect(document.querySelector('.detail')).toHaveTextContent('Fixed');
  });

  it('links a finding to the run that found it, and shows no run for one without', async () => {
    const other = await openPage();
    const link = screen.getByRole('link', { name: 'Open run' });
    expect(link).toHaveAttribute('href', '/sessions/s1?run=run-7');
    expect(link).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
    fireEvent.click(other);
    expect(document.querySelector('.detail')).toHaveTextContent('Weak TLS');
    expect(screen.queryByRole('link', { name: 'Open run' })).toBeNull();
  });

  it('filters by Fixed and Accepted Risk statuses', async () => {
    await openPage();
    const statusTrigger = screen.getByRole('button', { name: /Status:\s*All/i });
    fireEvent.click(statusTrigger);
    const menu = statusTrigger.parentElement?.querySelector('.menu') as HTMLElement;
    const option = Array.from(menu.querySelectorAll('button')).find((b) => b.textContent?.trim() === 'Accepted Risk');
    expect(option).toBeTruthy();
    fireEvent.click(option as HTMLButtonElement);
    expect(screen.getAllByText('Server banner').length).toBeGreaterThanOrEqual(1);
    expect(document.querySelector('.detail')).toHaveTextContent('Server banner');
    expect(screen.queryByText('Weak TLS')).not.toBeInTheDocument();
  });

  it('clears incompatible status filter so a newly created finding is visible', async () => {
    const newFinding: Finding = {
      id: 'find-new',
      sessionId: 's1',
      runId: null,
      title: 'Freshly created finding',
      severity: 'medium',
      cvss: 5.5,
      location: '/fresh',
      status: 'candidate',
      createdAt: '2026-12-29T00:00:00Z',
    };
    const items: Finding[] = [
      { ...newFinding, id: 'find-1', title: 'SQL injection', severity: 'high', cvss: 8.8 },
      { ...newFinding, id: 'find-2', title: 'Weak TLS', severity: 'high', cvss: 7.1 },
      { ...newFinding, id: 'find-4', title: 'Server banner', severity: 'info', cvss: 0.0, status: 'accepted_risk' },
    ];
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => [...items]);
    h.api.findings.create.mockImplementationOnce(async () => {
      items.push(newFinding);
      return newFinding;
    });

    try {
      await openPage();
      const statusTrigger = screen.getByRole('button', { name: /Status:\s*All/i });
      fireEvent.click(statusTrigger);
      const menu = statusTrigger.parentElement?.querySelector('.menu') as HTMLElement;
      const option = Array.from(menu.querySelectorAll('button')).find((b) => b.textContent?.trim() === 'Accepted Risk');
      fireEvent.click(option as HTMLButtonElement);
      expect(screen.queryByText('SQL injection')).not.toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: 'New Finding' }));
      fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Freshly created finding' } });
      fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

      expect((await screen.findAllByText('Freshly created finding')).length).toBeGreaterThanOrEqual(1);
      expect(document.querySelector('.detail')).toHaveTextContent('Freshly created finding');
      expect(screen.getByRole('button', { name: /Status:\s*All/i })).toBeInTheDocument();
    } finally {
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });

  it('keeps long locations wrapped inside the detail panel with a gap', async () => {
    const longLocation = 'http://localhost:8081/vulnerabilities/sqli_blind/ - parameter: id';
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => [
      {
        id: 'find-long',
        sessionId: 's1',
        title: 'Blind SQL injection',
        severity: 'high',
        cvss: 8.8,
        location: longLocation,
        status: 'candidate',
        createdAt: '2026-12-29T00:00:00Z',
      } as Finding,
    ]);

    try {
      await openPage().catch(() => undefined);
      expect((await screen.findAllByText(longLocation)).length).toBeGreaterThanOrEqual(1);
      const detail = document.querySelector('.detail');
      expect(detail).not.toBeNull();
      const kvRows = Array.from(detail?.querySelectorAll('.kv') ?? []);
      const locationRow = kvRows.find((row) => row.querySelector('.k')?.textContent?.trim() === 'Location');
      expect(locationRow).toBeDefined();
      expect(locationRow?.querySelector('.v')).toHaveTextContent(longLocation);

      const css = readFileSync(resolve(__dirname, '../../styles/design.css'), 'utf8');
      expect(css).toMatch(/\.kv\s*\{[^}]*gap:\s*12px/s);
      expect(css).toMatch(/\.kv\s+\.k\s*\{[^}]*flex-shrink:\s*0/s);
      expect(css).toMatch(/\.kv\s+\.v\s*\{[^}]*min-width:\s*0[^}]*overflow-wrap:\s*anywhere/s);
    } finally {
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });

  it('moves focus and selection across findings with ArrowDown and ArrowUp without mobile scroll', async () => {
    h.phone = true;
    await openPage();
    const first = screen.getAllByText('SQL injection')[0]?.closest('[role="button"]') as HTMLElement;
    const second = screen.getByText('Weak TLS').closest('[role="button"]') as HTMLElement;
    const third = screen.getByText('Missing HSTS').closest('[role="button"]') as HTMLElement;
    const detail = document.querySelector('.detail');

    first.focus();
    fireEvent.keyDown(first, { key: 'ArrowUp' });
    expect(document.activeElement).toBe(first);

    fireEvent.keyDown(first, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(second);
    expect(detail).toHaveTextContent('Weak TLS');

    // Crosses severity group boundary (high -> low).
    fireEvent.keyDown(second, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(third);
    expect(detail).toHaveTextContent('Missing HSTS');

    fireEvent.keyDown(third, { key: 'ArrowUp' });
    expect(document.activeElement).toBe(second);
    expect(detail).toHaveTextContent('Weak TLS');

    await new Promise((r) => requestAnimationFrame(r));
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  describe('CVSS vector and references', () => {
    const vector = 'CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H';
    const url = 'https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html';
    const show = async (fields: Partial<Finding>) => {
      const [first, ...rest] = await h.api.findings.list();
      h.api.findings.list.mockResolvedValueOnce([{ ...first!, ...fields }, ...rest]);
      await openPage('/findings?session=s1&finding=find-1');
      return document.querySelector('.detail') as HTMLElement;
    };

    it('shows both, with only web addresses as links', async () => {
      const detail = await show({ cvssVector: vector, references: [url, 'OWASP Testing Guide 4.7.5', 'javascript:alert(1)'] });
      const row = Array.from(detail.querySelectorAll('.kv')).find((r) => r.querySelector('.k')?.textContent === 'CVSS vector');
      expect(row?.querySelector('.v')).toHaveTextContent(vector);

      const list = screen.getByRole('list', { name: 'References' });
      expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
        url,
        'OWASP Testing Guide 4.7.5',
        'javascript:alert(1)',
      ]);
      const links = within(list).getAllByRole('link');
      expect(links).toHaveLength(1);
      expect(links[0]).toHaveAttribute('href', url);
      expect(links[0]).toHaveAttribute('target', '_blank');
      expect(links[0]).toHaveAttribute('rel', 'noopener noreferrer');
    });

    it.each([
      ['missing', {}],
      ['empty', { cvssVector: null, references: [] }],
      ['blank', { cvssVector: '', references: ['  '] }],
    ])('shows neither when they are %s', async (_, fields) => {
      const detail = await show(fields);
      expect(detail).toHaveTextContent('SQL injection');
      expect(detail).not.toHaveTextContent('CVSS vector');
      expect(detail).not.toHaveTextContent('References');
    });
  });

  it.each([
    ['CWE-639', 'https://cwe.mitre.org/data/definitions/639.html'],
    ['CWE-79: Cross-site Scripting', 'https://cwe.mitre.org/data/definitions/79.html'],
    ['CWE-CWE-89', 'https://cwe.mitre.org/data/definitions/89.html'],
    ['cwe-079', 'https://cwe.mitre.org/data/definitions/79.html'],
    ['CWE-79, CWE-89', 'https://cwe.mitre.org/data/definitions/79.html'],
  ])('links %s to its MITRE CWE definition', async (cwe, expectedHref) => {
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => [
      {
        id: 'find-cwe',
        sessionId: 's1',
        title: 'Linked CWE finding',
        severity: 'high',
        cvss: 8.2,
        location: '/api/orders',
        cwe,
        status: 'candidate',
        createdAt: '2026-12-29T00:00:00Z',
      } as Finding,
    ]);

    try {
      await openPage().catch(() => undefined);
      const link = await screen.findByRole('link', { name: cwe });
      expect(link).toHaveAttribute('href', expectedHref);
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
      expect(link).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
      expect(link.closest('.kv')).toHaveClass('phone:items-center', 'phone:py-0!');
    } finally {
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });

  it.each(['CWE-TBD', 'custom-label', 'CWE-', '89', 'CWE-0', 'NOTCWE-89'])(
    'leaves %s as plain text without a link',
    async (cwe) => {
      const origList = h.api.findings.list.getMockImplementation();
      h.api.findings.list.mockImplementation(async () => [
        {
          id: 'find-cwe-plain',
          sessionId: 's1',
          title: 'Plain CWE finding',
          severity: 'low',
          cvss: 3.1,
          location: '/api/info',
          cwe,
          status: 'candidate',
          createdAt: '2026-12-29T00:00:00Z',
        } as Finding,
      ]);

      try {
        await openPage().catch(() => undefined);
        const value = await screen.findByText(cwe);
        expect(value.closest('a')).toBeNull();
        expect(screen.queryByRole('link', { name: cwe })).not.toBeInTheDocument();
        expect(value.closest('.kv')).not.toHaveClass('phone:py-0!');
      } finally {
        if (origList) h.api.findings.list.mockImplementation(origList);
      }
    },
  );

  it('keeps the initially selected finding when new findings arrive', async () => {
    const high: Finding = {
      id: 'find-high',
      sessionId: 's1',
      runId: null,
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.8,
      location: '10.0.0.5',
      status: 'candidate',
      createdAt: '2026-12-01T00:00:00Z',
    };
    const critical: Finding = {
      ...high,
      id: 'find-crit',
      title: 'Remote code execution',
      severity: 'critical',
      cvss: 9.8,
    };
    const low: Finding = {
      ...high,
      id: 'find-low',
      title: 'Missing header',
      severity: 'low',
      cvss: 3.1,
    };
    let items: Finding[] = [high];
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => [...items]);

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      expect((await screen.findAllByText('SQL injection')).length).toBeGreaterThanOrEqual(1);
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');

      items = [critical, high];
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['findings'] });
      });
      expect(await screen.findByText('Remote code execution')).toBeInTheDocument();
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');
      expect(document.querySelector('.detail')).not.toHaveTextContent('Remote code execution');

      items = [critical, high, low];
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['findings'] });
      });
      expect(await screen.findByText('Missing header')).toBeInTheDocument();
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');
    } finally {
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });

  it('falls back when the selected finding disappears and stays on the fallback when a critical finding arrives', async () => {
    const first: Finding = {
      id: 'find-1',
      sessionId: 's1',
      runId: null,
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.8,
      location: '10.0.0.5',
      status: 'candidate',
      createdAt: '2026-12-01T00:00:00Z',
    };
    const second: Finding = {
      ...first,
      id: 'find-2',
      title: 'Weak TLS',
      cvss: 7.1,
    };
    const critical: Finding = {
      ...first,
      id: 'find-crit',
      title: 'Remote code execution',
      severity: 'critical',
      cvss: 9.8,
    };
    let items: Finding[] = [first, second];
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => [...items]);

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings?session=s1&finding=find-2']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      expect((await screen.findAllByText('Weak TLS')).length).toBeGreaterThanOrEqual(1);
      expect(document.querySelector('.detail')).toHaveTextContent('Weak TLS');

      items = [first];
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['findings'] });
      });
      await waitFor(() => {
        expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');
      });

      items = [critical, first];
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['findings'] });
      });
      expect(await screen.findByText('Remote code execution')).toBeInTheDocument();
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');
      expect(document.querySelector('.detail')).not.toHaveTextContent('Remote code execution');
    } finally {
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });

  it('moves selection when a filter hides it and keeps the replacement when a more severe match arrives', async () => {
    const high: Finding = {
      id: 'find-high',
      sessionId: 's1',
      runId: null,
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.8,
      location: '10.0.0.5',
      status: 'candidate',
      createdAt: '2026-12-01T00:00:00Z',
    };
    const low: Finding = {
      ...high,
      id: 'find-low',
      title: 'Missing HSTS',
      severity: 'low',
      cvss: 3.1,
    };
    const higherLow: Finding = {
      ...high,
      id: 'find-low-2',
      title: 'Cookie without Secure',
      severity: 'low',
      cvss: 3.9,
    };
    let items: Finding[] = [high, low];
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => [...items]);

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      expect((await screen.findAllByText('SQL injection')).length).toBeGreaterThanOrEqual(1);
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');

      const sevTrigger = screen.getByRole('button', { name: /Severity:\s*All/i });
      fireEvent.click(sevTrigger);
      const menu = sevTrigger.parentElement?.querySelector('.menu') as HTMLElement;
      const lowOption = Array.from(menu.querySelectorAll('button')).find((b) => b.textContent?.trim() === 'Low');
      expect(lowOption).toBeTruthy();
      fireEvent.click(lowOption as HTMLButtonElement);
      expect(document.querySelector('.detail')).toHaveTextContent('Missing HSTS');

      items = [high, higherLow, low];
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['findings'] });
      });
      expect(await screen.findByText('Cookie without Secure')).toBeInTheDocument();
      expect(document.querySelector('.detail')).toHaveTextContent('Missing HSTS');
      expect(document.querySelector('.detail')).not.toHaveTextContent('Cookie without Secure');
    } finally {
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });

  it('clears stale auto-selection when visiting an empty session before returning', async () => {
    const high: Finding = {
      id: 'find-high',
      sessionId: 's1',
      runId: null,
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.8,
      location: '10.0.0.5',
      status: 'candidate',
      createdAt: '2026-12-01T00:00:00Z',
    };
    const critical: Finding = {
      ...high,
      id: 'find-crit',
      title: 'Remote code execution',
      severity: 'critical',
      cvss: 9.8,
    };
    let s1Items: Finding[] = [high];
    const origSessions = h.api.sessions.list.getMockImplementation();
    const origList = h.api.findings.list.getMockImplementation();
    h.api.sessions.list.mockImplementation(async () => [
      { id: 's1', name: 'Session A', findingsCount: s1Items.length },
      { id: 's2', name: 'Session B', findingsCount: 0 },
    ]);
    h.api.findings.list.mockImplementation(async (sessionId?: string | null) =>
      sessionId === 's1' ? [...s1Items] : [],
    );

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings?session=s1']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      expect((await screen.findAllByText('SQL injection')).length).toBeGreaterThanOrEqual(1);
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');

      s1Items = [critical, high];
      await act(async () => {
        await qc.refetchQueries({ queryKey: ['findings'] });
      });
      expect(await screen.findByText('Remote code execution')).toBeInTheDocument();
      expect(document.querySelector('.detail')).toHaveTextContent('SQL injection');

      const switchSession = async (name: string) => {
        const trigger = screen.getByRole('button', { name: /Session:/i });
        fireEvent.click(trigger);
        const menu = trigger.parentElement?.querySelector('.menu') as HTMLElement;
        const option = Array.from(menu.querySelectorAll('button')).find((b) => b.textContent?.trim() === name);
        expect(option).toBeTruthy();
        fireEvent.click(option as HTMLButtonElement);
      };

      await switchSession('Session B');
      expect(await screen.findByText('No findings match.')).toBeInTheDocument();

      await switchSession('Session A');
      await waitFor(() => {
        expect(document.querySelector('.detail')).toHaveTextContent('Remote code execution');
      });
      expect(document.querySelector('.detail')).not.toHaveTextContent('SQL injection');
    } finally {
      if (origSessions) h.api.sessions.list.mockImplementation(origSessions);
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });
});
