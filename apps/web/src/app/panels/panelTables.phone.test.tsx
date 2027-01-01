import { readFileSync } from 'node:fs';
import path from 'node:path';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import {
  createMockClient,
  type ApiClient,
  type EvidenceEntry,
  type Finding,
  type InterceptionEvent,
  type InterceptionRule,
} from '@redcell/api-client';
import { useUI } from '@/store/ui';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  useApi: () => h.client,
}));

import { AttackSurfacePanel } from './AttackSurfacePanel';
import { FindingsPanel } from './FindingsPanel';
import { InterceptionPanel } from './InterceptionPanel';
import { LootPanel } from './LootPanel';
import { ProxyPanel } from './ProxyPanel';

function renderPanel(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function withMobileCss(phone: boolean, run: () => Promise<void> | void) {
  const style = document.createElement('style');
  style.textContent = mobileCss;
  document.head.appendChild(style);
  if (phone) document.documentElement.classList.add('rc-phone');
  else document.documentElement.classList.remove('rc-phone');
  return Promise.resolve(run()).finally(() => {
    document.documentElement.classList.remove('rc-phone');
    style.remove();
  });
}

beforeEach(() => {
  h.client = createMockClient();
  useUI.setState({ activeSessionId: 'ses-acme', selection: null });
});

afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
});

describe('session panel tables on a phone', () => {
  it('keeps the desktop Findings table layout when rc-phone is not active', async () => {
    await withMobileCss(false, async () => {
      renderPanel(<FindingsPanel />);
      await screen.findByText('RC-001');
      const table = screen.getByRole('table');
      const thead = table.querySelector('thead') as HTMLElement;
      const tbody = table.querySelector('tbody') as HTMLElement;
      const row = tbody.querySelector('tr') as HTMLElement;

      expect(getComputedStyle(table).display).not.toBe('block');
      expect(getComputedStyle(thead).display).not.toBe('none');
      expect(getComputedStyle(tbody).display).not.toBe('block');
      expect(getComputedStyle(row).display).not.toBe('grid');
    });
  });

  it('leaves the shared phone cards of the list pages without the panel sizing rules', async () => {
    await withMobileCss(true, () => {
      render(
        <table className="tbl tbl-cards">
          <tbody>
            <tr>
              <td data-label="Host">10.0.0.5</td>
            </tr>
          </tbody>
        </table>,
      );
      const cell = screen.getByText('10.0.0.5');
      expect(getComputedStyle(cell).display).toBe('flex');
      expect(getComputedStyle(cell).minWidth).not.toBe('0px');
      expect(getComputedStyle(cell.closest('tr') as HTMLElement).gridTemplateColumns).not.toBe('minmax(0px, 1fr)');
    });
  });

  it('turns Findings rows into phone cards with visible actions and a full-width detail drawer', async () => {
    const base = createMockClient();
    const evidence: EvidenceEntry[] = [
      {
        id: 'ev-1',
        method: 'GET',
        url: 'https://app.acme-corp.io/api/v2/search?q=1',
        status: 500,
        ts: '2026-12-01T09:00:00Z',
        requestHeaders: 'Host: app.acme-corp.io',
        responseBody: 'SQL syntax error',
      },
    ];
    h.client = {
      ...base,
      proxy: {
        ...base.proxy,
        evidence: async () => evidence,
      },
      files: {
        ...base.files,
        forFinding: async () => [
          {
            id: 'file-1',
            sessionId: 'ses-acme',
            filename: 'very-long-proof-of-concept-trace-output.txt',
            kind: 'report',
            contentType: 'text/plain',
            size: 2048,
            visibility: 'internal',
            source: 'sqlmap',
            findingId: 'RC-001',
            createdAt: '2026-12-01T09:00:00Z',
          },
        ],
      },
    };

    await withMobileCss(true, async () => {
      renderPanel(<FindingsPanel />);
      const idCell = await screen.findByText('RC-001');
      const table = screen.getByRole('table');
      expect(table).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(table).display).toBe('block');
      expect(getComputedStyle(table.querySelector('thead') as HTMLElement).display).toBe('none');
      expect(getComputedStyle(table.querySelector('tbody') as HTMLElement).display).toBe('block');

      const row = idCell.closest('tr') as HTMLElement;
      const rowStyle = getComputedStyle(row);
      expect(rowStyle.display).toBe('grid');
      expect(rowStyle.gridTemplateColumns).toBe('minmax(0px, 1fr)');

      const cells = Array.from(row.querySelectorAll('td'));
      expect(cells.map((c) => c.getAttribute('data-label'))).toEqual([
        'ID',
        'Severity',
        'Title',
        'Location',
        'Status',
        'Retest',
        null,
      ]);

      const titleCell = cells[2] as HTMLElement;
      const locationCell = cells[3] as HTMLElement;
      const retestCell = cells[5] as HTMLElement;
      const actionsCell = cells[6] as HTMLElement;

      expect(titleCell).toHaveClass('panel-card-stack');
      expect(getComputedStyle(titleCell).flexDirection).toBe('column');
      expect(locationCell).toHaveClass('panel-card-stack');
      expect(getComputedStyle(locationCell).overflowWrap).toBe('anywhere');
      expect(getComputedStyle(retestCell).display).toBe('none');

      expect(actionsCell).toHaveClass('panel-card-actions');
      const actionWrap = actionsCell.firstElementChild as HTMLElement;
      expect(getComputedStyle(actionWrap).flexWrap).toBe('wrap');
      for (const button of actionsCell.querySelectorAll('button')) {
        expect(getComputedStyle(button).minHeight).toBe('44px');
      }

      fireEvent.click(row);
      const collapse = await screen.findByRole('button', { name: /Collapse/i });
      const detailRow = collapse.closest('tr') as HTMLElement;
      expect(detailRow).toHaveClass('panel-card-detail');
      expect(getComputedStyle(detailRow).marginTop).toBe('-8px');
      const detailCell = detailRow.querySelector('td[colspan]') as HTMLElement;
      expect(getComputedStyle(detailCell).display).toBe('block');
      expect(getComputedStyle(detailCell).textAlign).toBe('left');
      expect(getComputedStyle(detailCell).minWidth).toBe('0px');
      expect(getComputedStyle(detailCell).paddingBottom).toBe('0px');
      expect(collapse).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

      const fileLink = await screen.findByRole('link', { name: /very-long-proof-of-concept-trace-output\.txt/ });
      expect(fileLink).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

      const evButton = await screen.findByRole('button', { name: /GET/ });
      expect(evButton).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
      fireEvent.click(evButton);
      const reqHeaders = await screen.findByText('Req Headers');
      const grid = reqHeaders.parentElement?.parentElement as HTMLElement;
      expect(grid).toHaveClass('phone:grid-cols-1', 'phone:ml-0');
    });
  });

  it('turns Loot rows into phone cards with a full-width copy button', async () => {
    await withMobileCss(true, async () => {
      renderPanel(<LootPanel />);
      const labelCell = await screen.findByText('admin@acme-corp.io');
      const table = screen.getByRole('table');
      expect(table).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(table).display).toBe('block');
      expect(getComputedStyle(table.querySelector('thead') as HTMLElement).display).toBe('none');

      const row = labelCell.closest('tr') as HTMLElement;
      const cells = Array.from(row.querySelectorAll('td'));
      expect(cells.map((c) => c.getAttribute('data-label'))).toEqual([
        'Kind',
        'Label',
        'Value',
        'Source',
        'When',
      ]);
      const copyBtn = cells[2]!.querySelector('button') as HTMLElement;
      expect(copyBtn).toHaveClass('phone:max-w-none', 'phone:whitespace-normal', 'phone:break-all');
      expect(copyBtn).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
    });
  });

  it('turns Attack surface rows into phone cards and hides empty optional cells', async () => {
    const base = createMockClient();
    h.client = {
      ...base,
      attackSurface: {
        ...base.attackSurface,
        hosts: async () => [
          {
            id: 'h-empty',
            sessionId: 'ses-acme',
            host: 'minimal.internal.acme-corp.io',
            ip: '10.0.0.5',
            ports: [],
            tech: [],
            source: 'subfinder',
          },
        ],
      },
    };

    await withMobileCss(true, async () => {
      renderPanel(<AttackSurfacePanel />);
      const hostCell = await screen.findByText('minimal.internal.acme-corp.io');
      const table = screen.getByRole('table');
      expect(table).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(table).display).toBe('block');
      expect(getComputedStyle(table.querySelector('thead') as HTMLElement).display).toBe('none');

      const row = hostCell.closest('tr') as HTMLElement;
      const cells = Array.from(row.querySelectorAll('td'));
      expect(cells.map((c) => c.getAttribute('data-label'))).toEqual([
        null,
        'IP',
        'Ports',
        'Tech',
        'Source',
      ]);
      expect(getComputedStyle(cells[2]!).display).toBe('none');
      expect(getComputedStyle(cells[3]!).display).toBe('none');
    });
  });

  it('turns Proxy rows and expanded traffic detail into phone cards', async () => {
    const base = createMockClient();
    h.client = {
      ...base,
      proxy: {
        ...base.proxy,
        history: async () => [
          {
            id: '1042',
            method: 'GET',
            url: 'https://app.acme-corp.io/api/v2/search?q=1&sort=desc',
            status: 500,
            length: '1.2k',
            ts: '2026-12-01T09:00:00Z',
            requestHeaders: 'GET /api/v2/search HTTP/1.1',
            responseBody: 'Internal error',
          },
        ],
      },
    };

    await withMobileCss(true, async () => {
      renderPanel(<ProxyPanel />);
      const urlCell = await screen.findByText('https://app.acme-corp.io/api/v2/search?q=1&sort=desc');
      const table = screen.getByRole('table');
      expect(table).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(table).display).toBe('block');
      expect(getComputedStyle(table.querySelector('thead') as HTMLElement).display).toBe('none');

      const row = urlCell.closest('tr') as HTMLElement;
      const cells = Array.from(row.querySelectorAll('td'));
      expect(cells.map((c) => c.getAttribute('data-label'))).toEqual([
        '#',
        'Method',
        'URL',
        'Status',
        'Type',
        'Len',
        'When',
      ]);
      expect(urlCell).toHaveClass('panel-card-stack', 'panel-card-val');
      expect(getComputedStyle(urlCell).maxWidth).toBe('none');
      expect(getComputedStyle(urlCell).whiteSpace).toBe('normal');
      expect(getComputedStyle(cells[4]!).display).toBe('none');

      fireEvent.click(row);
      const reqHeaders = await screen.findByText('Request Headers');
      const detailRow = reqHeaders.closest('tr') as HTMLElement;
      expect(detailRow).toHaveClass('panel-card-detail');
      const detailCell = detailRow.querySelector('td[colspan]') as HTMLElement;
      expect(getComputedStyle(detailCell).display).toBe('block');
      expect(getComputedStyle(detailCell).textAlign).toBe('left');
      const trafficGrid = reqHeaders.closest('.grid') as HTMLElement;
      expect(trafficGrid).toHaveClass('phone:grid-cols-1');
      const bindBtn = await screen.findByRole('button', { name: 'Bind to finding' });
      expect(bindBtn.firstElementChild).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
      fireEvent.click(bindBtn);
      expect(screen.getByRole('listbox')).toHaveClass('phone:max-w-[calc(100vw-32px)]');
    });
  });

  it.each([
    ['desktop', false],
    ['phone', true],
  ])('renders the Proxy binding listbox outside detail clipping boundaries on %s when an entry has no captured traffic', async (_, phone) => {
    const base = createMockClient();
    const bindEvidence = vi.fn(base.proxy.bindEvidence);
    const findings: Finding[] = [
      { id: 'RC-001', sessionId: 'ses-acme', title: 'SQL injection in search', severity: 'critical', cvss: 9.8, location: '/search', status: 'verified', createdAt: '2026-12-01T09:00:00Z' },
      { id: 'RC-002', sessionId: 'ses-acme', title: 'Stored XSS in profile', severity: 'high', cvss: 8.1, location: '/profile', status: 'verified', createdAt: '2026-12-01T09:05:00Z' },
      { id: 'RC-003', sessionId: 'ses-acme', title: 'Missing CSRF token', severity: 'medium', cvss: 5.4, location: '/settings', status: 'candidate', createdAt: '2026-12-01T09:10:00Z' },
      { id: 'RC-004', sessionId: 'ses-acme', title: 'Verbose server banner', severity: 'low', cvss: 3.1, location: '/health', status: 'candidate', createdAt: '2026-12-01T09:15:00Z' },
    ];
    h.client = {
      ...base,
      findings: { ...base.findings, list: async () => findings },
      proxy: {
        ...base.proxy,
        bindEvidence,
        history: async () => [
          {
            id: '1099',
            method: 'GET',
            url: 'https://app.acme-corp.io/health',
            status: 200,
            length: '0',
            ts: '2026-12-01T09:20:00Z',
          },
        ],
      },
    };

    await withMobileCss(phone, async () => {
      renderPanel(<ProxyPanel />);
      const urlCell = await screen.findByText('https://app.acme-corp.io/health');
      fireEvent.click(urlCell.closest('tr') as HTMLElement);

      const emptyNote = await screen.findByText('No detailed traffic captured for this entry.');
      const detailRow = emptyNote.closest('tr') as HTMLElement;
      const detailWrap = emptyNote.parentElement as HTMLElement;
      expect(detailRow).toHaveClass('panel-card-detail');
      expect(detailWrap).toHaveClass('overflow-hidden');

      const bindBtn = await screen.findByRole('button', { name: 'Bind to finding' });
      fireEvent.click(bindBtn);

      const listbox = screen.getByRole('listbox');
      expect(detailRow.contains(listbox)).toBe(false);
      expect(detailWrap.contains(listbox)).toBe(false);
      expect(listbox.parentElement).toBe(document.body);
      expect(listbox.style.position).toBe('fixed');

      fireEvent.click(within(listbox).getByRole('button', { name: 'LOW: Verbose server banner' }));
      await waitFor(() => {
        expect(bindEvidence).toHaveBeenCalledWith('ses-acme', 'RC-004', ['1099']);
      });
      expect(screen.queryByRole('listbox')).toBeNull();
    });
  });

  it('turns Interception Pending, Rules, and History tables into phone cards with reachable actions', async () => {
    const base = createMockClient();
    const rules: InterceptionRule[] = [
      {
        id: 'rule-1',
        sessionId: 'ses-acme',
        pattern: 'rm -rf',
        patternType: 'literal',
        toolFilter: 'shell',
        action: 'pause',
        createdAt: '2026-12-01T09:00:00Z',
      },
    ];
    const events: InterceptionEvent[] = [
      {
        id: 'ev-p',
        runId: 'run-1',
        sessionId: 'ses-acme',
        toolName: 'shell',
        arguments: { command: 'nmap -sV app.acme-corp.io' },
        ruleId: 'rule-1',
        status: 'pending',
        createdAt: '2026-12-01T09:00:00Z',
      },
      {
        id: 'ev-h',
        runId: 'run-1',
        sessionId: 'ses-acme',
        toolName: 'sqlmap',
        arguments: {
          command: `sqlmap -u "https://app.acme-corp.io/search?q=${'a'.repeat(120)}" --batch --risk=2 --level=3`,
        },
        status: 'approved',
        decidedBy: 'human',
        decidedAt: '2026-12-01T09:05:00Z',
        createdAt: '2026-12-01T09:00:00Z',
      },
    ];
    h.client = {
      ...base,
      interceptions: {
        ...base.interceptions,
        listRules: async () => rules,
        listEvents: async (_sid, opts) =>
          opts?.status ? events.filter((e) => e.status === opts.status) : events,
      },
    };

    await withMobileCss(true, async () => {
      renderPanel(<InterceptionPanel />);

      const approve = await screen.findByRole('button', { name: 'Approve' });
      const pendingTable = screen.getByRole('table');
      expect(pendingTable).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(pendingTable).display).toBe('block');
      expect(getComputedStyle(approve).minHeight).toBe('44px');
      const deny = screen.getByRole('button', { name: 'Deny' });
      expect(getComputedStyle(deny).minHeight).toBe('44px');
      const pendingCells = Array.from(approve.closest('tr')!.querySelectorAll('td'));
      expect(pendingCells.map((c) => c.getAttribute('data-label'))).toEqual([
        'Tool',
        'Arguments',
        'Rule',
        'When',
        null,
      ]);
      expect(pendingCells[1]).toHaveClass('panel-card-stack', 'panel-card-val');

      fireEvent.click(screen.getByRole('button', { name: 'Rules' }));
      const deleteBtn = await screen.findByRole('button', { name: 'Delete' });
      const rulesTable = screen.getByRole('table');
      expect(rulesTable).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(rulesTable).display).toBe('block');
      expect(getComputedStyle(deleteBtn).minHeight).toBe('44px');
      const rulesCells = Array.from(deleteBtn.closest('tr')!.querySelectorAll('td'));
      expect(rulesCells.map((c) => c.getAttribute('data-label'))).toEqual([
        'Pattern',
        'Type',
        'Tool',
        'Action',
        'Created',
        null,
      ]);

      fireEvent.click(screen.getByRole('button', { name: 'History' }));
      const toolCell = await screen.findByText('sqlmap');
      const historyTable = screen.getByRole('table');
      expect(historyTable).toHaveClass('tbl-cards', 'panel-cards');
      expect(getComputedStyle(historyTable).display).toBe('block');
      const historyCells = Array.from(toolCell.closest('tr')!.querySelectorAll('td'));
      expect(historyCells.map((c) => c.getAttribute('data-label'))).toEqual([
        'Tool',
        'Arguments',
        'Status',
        'Decided by',
        'When',
      ]);
      expect(historyCells[1]).toHaveClass('panel-card-stack', 'panel-card-val');
      const showAll = within(historyCells[1]!).getByRole('button', { name: 'Show all' });
      expect(showAll).toHaveAttribute('aria-expanded', 'false');
      expect(showAll).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
    });
  });
});
