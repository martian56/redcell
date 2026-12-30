import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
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
    finding('find-1', 'SQL injection', 8.8),
    finding('find-2', 'Weak TLS', 7.1),
    { ...finding('find-3', 'Missing HSTS', 3.7), severity: 'low', status: 'fixed' },
    { ...finding('find-4', 'Server banner', 0.0), severity: 'info', status: 'accepted_risk' },
  ] as Finding[];
  return {
    phone: false,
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
vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.phone }));

import { FindingsPage } from './FindingsPage';

const original = Element.prototype.scrollIntoView;
const scrollIntoView = vi.fn();
const designCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/design.css'), 'utf8');

async function openPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/findings']}>
        <FindingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return (await screen.findByText('Weak TLS')).closest('[role="button"]') as HTMLElement;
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

  it('keeps a long location value wrapped and separated from its label', async () => {
    const longLocation = 'http://localhost:8081/vulnerabilities/sqli_blind/ - parameter: id';
    const items: Finding[] = [
      {
        id: 'find-long',
        sessionId: 's1',
        runId: null,
        title: 'Blind SQL injection',
        severity: 'high',
        cvss: 8.2,
        location: longLocation,
        status: 'candidate',
        createdAt: '2026-12-29T00:00:00Z',
      },
    ];
    const origList = h.api.findings.list.getMockImplementation();
    h.api.findings.list.mockImplementation(async () => items);
    const style = document.createElement('style');
    style.textContent = designCss;
    document.head.appendChild(style);

    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/findings']}>
            <FindingsPage />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await screen.findAllByText('Blind SQL injection');
      const rows = Array.from(document.querySelectorAll('.detail .kv'));
      const locationRow = rows.find((row) => row.querySelector('.k')?.textContent?.trim() === 'Location') as HTMLElement;
      expect(locationRow).toBeTruthy();
      const label = locationRow.querySelector('.k') as HTMLElement;
      const value = locationRow.querySelector('.v') as HTMLElement;

      expect(label).toHaveTextContent('Location');
      expect(value).toHaveTextContent(longLocation);
      expect(value).toHaveClass('mono');

      const rowStyle = getComputedStyle(locationRow);
      const labelStyle = getComputedStyle(label);
      const valueStyle = getComputedStyle(value);
      expect(rowStyle.display).toBe('flex');
      expect(rowStyle.gap).toBe('12px');
      expect(labelStyle.flexShrink).toBe('0');
      expect(valueStyle.minWidth).toBe('0px');
      expect(valueStyle.overflowWrap).toBe('anywhere');
    } finally {
      style.remove();
      if (origList) h.api.findings.list.mockImplementation(origList);
    }
  });
});
