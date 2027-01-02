import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  toast: vi.fn(),
}));
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  useApi: () => h.client,
}));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { FindingsPanel } from './FindingsPanel';

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <FindingsPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
  useUI.setState({ activeSessionId: 'ses-acme', selection: null });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('FindingsPanel', () => {
  it('keeps the toolbar and New Finding button visible when there are zero findings', async () => {
    const base = createMockClient();
    h.client = {
      ...base,
      findings: { ...base.findings, list: async () => [] },
    };
    show();
    expect(await screen.findByText('No findings yet. Create a finding to get started.')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Filter findings...')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New Finding' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Export CSV' })).toBeDisabled();
  });

  it('exports only the filtered findings as CSV and disables the button when none match', async () => {
    let capturedBlob: Blob | null = null;
    vi.spyOn(URL, 'createObjectURL').mockImplementation((obj) => {
      capturedBlob = obj as Blob;
      return 'blob:findings';
    });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    let downloadedName = '';
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      downloadedName = this.download;
    });

    show();
    await screen.findByText('RC-001');
    const exportBtn = screen.getByRole('button', { name: 'Export CSV' });
    expect(exportBtn).toBeEnabled();
    expect(exportBtn).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

    const search = screen.getByPlaceholderText('Filter findings...');
    fireEvent.change(search, { target: { value: 'RC-002' } });
    await waitFor(() => expect(screen.queryByText('RC-001')).not.toBeInTheDocument());
    expect(screen.getByText('RC-002')).toBeInTheDocument();

    fireEvent.click(exportBtn);
    expect(downloadedName).toBe('findings-ses-acme.csv');
    expect(capturedBlob).not.toBeNull();
    const text = (await capturedBlob!.text()).replace(/^\uFEFF/, '');
    const lines = text.split('\r\n');
    expect(lines[0]).toBe('ID,Severity,CVSS,CWE,Title,Location,Status,Retest,Created');
    expect(lines).toHaveLength(2);
    expect(lines[1]).toContain('RC-002,critical,9.1,CWE-347,Auth bypass via JWT alg confusion,/oauth/token,Verified,,');

    fireEvent.change(search, { target: { value: 'no-matching-finding' } });
    await waitFor(() => expect(screen.getByText('No findings match the filter.')).toBeInTheDocument());
    expect(exportBtn).toBeDisabled();
  });

  it('supports creating, editing, status changes, and viewing audit history', async () => {
    show();
    await screen.findByText('RC-001');
    expect(screen.getAllByText('Fixed').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Accepted Risk').length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: 'New Finding' }));
    expect(await screen.findByRole('dialog', { name: 'New finding' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Open redirect' } });
    fireEvent.change(screen.getByLabelText('Location'), { target: { value: '/next' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    const rowTitle = await screen.findByText('Open redirect');
    const row = rowTitle.closest('tr') as HTMLElement;
    expect(await screen.findByText('Created finding')).toBeInTheDocument();

    const rowButtons = Array.from(row.querySelectorAll('button'));
    const markFixed = rowButtons.find((b) => b.textContent === 'Fixed');
    expect(markFixed).toBeTruthy();
    fireEvent.click(markFixed as HTMLButtonElement);
    await waitFor(() => expect(screen.getByText('Status changed')).toBeInTheDocument());

    const editBtn = rowButtons.find((b) => b.textContent === 'Edit');
    expect(editBtn).toBeTruthy();
    fireEvent.click(editBtn as HTMLButtonElement);
    expect(await screen.findByRole('dialog', { name: 'Edit finding' })).toBeInTheDocument();
    expect(screen.getByLabelText('Title')).toHaveValue('Open redirect');
  });

  it('shows error toast when Fixed or Accept Risk status mutation fails', async () => {
    h.toast.mockReset();
    const base = createMockClient();
    h.client = {
      ...base,
      findings: {
        ...base.findings,
        setStatus: vi.fn(async () => {
          throw Object.assign(new Error('500 Internal Server Error'), { status: 500, detail: 'Status update rejected' });
        }),
      },
    };
    show();
    const row = (await screen.findByText('RC-001')).closest('tr') as HTMLElement;
    const fixedBtn = Array.from(row.querySelectorAll('button')).find((b) => b.textContent === 'Fixed');
    fireEvent.click(fixedBtn as HTMLButtonElement);
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Status update rejected', 'error'));

    const acceptBtn = Array.from(row.querySelectorAll('button')).find((b) => b.textContent === 'Accept Risk');
    fireEvent.click(acceptBtn as HTMLButtonElement);
    await waitFor(() => expect(h.toast).toHaveBeenCalledTimes(2));
  });

  it('clears incompatible search, severity, and status filters after creating a finding', async () => {
    show();
    await screen.findByText('RC-001');
    const search = screen.getByPlaceholderText('Filter findings...');
    fireEvent.change(search, { target: { value: 'does-not-match' } });
    expect(await screen.findByText('No findings match the filter.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'New Finding' }));
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Visible new finding' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    expect(await screen.findByText('Visible new finding')).toBeInTheDocument();
    expect(search).toHaveValue('');
    expect(await screen.findByText('Created finding')).toBeInTheDocument();
  });

  it('opens and closes a finding with the keyboard', async () => {
    show();
    const row = (await screen.findByText('RC-001')).closest('tr') as HTMLElement;
    expect(row).toHaveAttribute('tabindex', '0');
    fireEvent.keyDown(row, { key: 'Enter' });
    expect(useUI.getState().selection).toEqual({ type: 'finding', id: 'RC-001' });
    expect(row).toHaveAttribute('aria-expanded', 'true');
    fireEvent.keyDown(row, { key: ' ' });
    expect(useUI.getState().selection).toBeNull();
  });

  it('leaves the keys of the buttons inside a finding row alone', async () => {
    show();
    const row = (await screen.findByText('RC-001')).closest('tr') as HTMLElement;
    fireEvent.keyDown(within(row).getByRole('button', { name: 'Edit' }), { key: 'Enter' });
    expect(useUI.getState().selection).toBeNull();
  });

  it('shows the matching finding count before and after filtering', async () => {
    show();
    await screen.findByText('RC-001');
    const status = screen.getByRole('status');
    const total = (await h.client.findings.list('ses-acme')).length;
    expect(total).toBeGreaterThan(1);
    expect(within(status).getByText(String(total))).toHaveAttribute('aria-hidden', 'true');
    expect(within(status).getByText(`${total} findings`)).toHaveClass('sr-only');

    fireEvent.change(screen.getByPlaceholderText('Filter findings...'), { target: { value: 'RC-001' } });
    expect(within(screen.getByRole('status')).getByText(`1 of ${total}`)).toHaveAttribute('aria-hidden', 'true');
    expect(within(screen.getByRole('status')).getByText(`1 of ${total} findings`)).toHaveClass('sr-only');

    fireEvent.change(screen.getByPlaceholderText('Filter findings...'), { target: { value: '   ' } });
    expect(within(screen.getByRole('status')).getByText(`0 of ${total}`)).toHaveAttribute('aria-hidden', 'true');
  });

  it('sorts newest first by default and by severity then CVSS when Most severe first is selected', async () => {
    const base = createMockClient();
    h.client = {
      ...base,
      findings: {
        ...base.findings,
        list: async () => [
          { id: 'f-high-low', sessionId: 'ses-acme', title: 'High lower', severity: 'high', cvss: 7.2, location: '/b', status: 'candidate', createdAt: '2026-12-02T00:00:00Z' },
          { id: 'f-info', sessionId: 'ses-acme', title: 'Info note', severity: 'info', cvss: 0.0, location: '/a', status: 'candidate', createdAt: '2026-12-03T00:00:00Z' },
          { id: 'f-crit', sessionId: 'ses-acme', title: 'Critical bug', severity: 'critical', cvss: 9.8, location: '/c', status: 'candidate', createdAt: '2026-12-01T00:00:00Z' },
          { id: 'f-high-top', sessionId: 'ses-acme', title: 'High higher', severity: 'high', cvss: 8.6, location: '/d', status: 'candidate', createdAt: '2026-12-01T12:00:00Z' },
        ],
      },
    };
    show();
    await screen.findByText('f-info');
    const rowIds = () =>
      Array.from(document.querySelectorAll('tbody tr')).map((r) => r.querySelector('td')?.textContent?.trim());

    expect(rowIds()).toEqual(['f-info', 'f-high-low', 'f-high-top', 'f-crit']);

    fireEvent.click(screen.getByText('Newest first'));
    fireEvent.click(within(screen.getByRole('listbox')).getByText('Most severe first'));
    expect(rowIds()).toEqual(['f-crit', 'f-high-top', 'f-high-low', 'f-info']);
  });

  it('shows remediation below description with line breaks kept when expanded', async () => {
    const base = createMockClient();
    const remediation = 'Use parameterized queries.\nRotate exposed credentials.';
    h.client = {
      ...base,
      findings: {
        ...base.findings,
        list: async () => [
          {
            id: 'f-rem',
            sessionId: 'ses-acme',
            title: 'SQL injection',
            severity: 'high',
            cvss: 8.2,
            location: '/search',
            status: 'candidate',
            description: 'Input is concatenated into SQL.',
            remediation,
            createdAt: '2026-12-03T00:00:00Z',
          },
          {
            id: 'f-norem',
            sessionId: 'ses-acme',
            title: 'Banner disclosure',
            severity: 'low',
            cvss: 2.0,
            location: '/',
            status: 'candidate',
            description: 'Server header is visible.',
            createdAt: '2026-12-02T00:00:00Z',
          },
        ],
      },
    };
    show();
    fireEvent.click(await screen.findByText('f-rem'));
    const heading = await screen.findByText('Remediation');
    expect(heading).toBeInTheDocument();
    const descHeading = screen.getByText('Description');
    expect(descHeading.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const text = heading.nextElementSibling as HTMLElement;
    expect(text.textContent).toBe(remediation);
    expect(text).toHaveClass('whitespace-pre-wrap');

    fireEvent.click(screen.getByText('f-norem'));
    expect(await screen.findByText('Server header is visible.')).toBeInTheDocument();
    expect(screen.queryByText('Remediation')).not.toBeInTheDocument();
  });
});
