import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Link, MemoryRouter, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient, type Finding, type Severity } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';
import { mutationCache } from '@/lib/query';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client, fileDownloadUrl: () => '#' }));

import { ReportsPage } from './ReportsPage';

const mobileStyle = document.createElement('style');
mobileStyle.textContent = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');

function Where() {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{pathname + search}</div>;
}

function renderReports(url = '/reports?session=ses-acme') {
  const qc = new QueryClient({ mutationCache, defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <ReportsPage />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
  useToasts.setState({ toasts: [] });
});

afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
  mobileStyle.remove();
});

it('counts fixed and accepted findings in the report preview but not dismissed ones', async () => {
  const findings = await h.client.findings.list('ses-acme');
  await h.client.findings.setStatus('RC-021', 'dismissed');
  expect((await h.client.sessions.get('ses-acme')).findingsCount).toBe(findings.length - 3);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/reports?session=ses-acme']}>
        <ReportsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText(`Prepared by REDCELL · ${findings.length - 1} findings`)).toBeInTheDocument();
  expect(screen.getByText(new RegExp(`The assessment recorded ${findings.length - 1} findings`))).toBeInTheDocument();
});

it('links each finding by priority to that finding', async () => {
  const findings = await h.client.findings.list('ses-acme');
  const { container } = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/reports?session=ses-acme']}>
        <ReportsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const critical = findings.find((f) => f.severity === 'critical' && f.status !== 'dismissed')!;
  const line = await screen.findByRole('link', { name: new RegExp(critical.title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')) });
  expect(line).toHaveAttribute('href', `/findings?session=ses-acme&finding=${critical.id}`);
  expect(line).toHaveClass('phone:min-h-[var(--rc-tap-min)]');
  expect(container.querySelectorAll('.findline:not(a)')).toHaveLength(0);
});

it('asks before deleting a report and calls remove only on confirm', async () => {
  const report = await h.client.reports.create('ses-acme', { title: 'Old report', formats: ['pdf'] });
  const remove = vi.spyOn(h.client.reports, 'remove');
  renderReports();
  const row = (await screen.findByText('Old report')).closest('tr')!;
  const deleteBtn = within(row).getByRole('button', { name: 'Delete' });

  fireEvent.click(deleteBtn);
  const dialog = screen.getByRole('dialog');
  expect(dialog).toHaveTextContent('Delete "Old report"? This cannot be undone.');
  expect(within(dialog).getByRole('button', { name: 'Cancel' })).toHaveFocus();
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(remove).not.toHaveBeenCalled();

  fireEvent.click(deleteBtn);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith(report.id));
  await waitFor(() => expect(screen.queryByText('Old report')).toBeNull());
});

it('clears the report URL parameter when the linked report is deleted', async () => {
  const first = await h.client.reports.create('ses-acme', { title: 'Linked report', formats: ['pdf'] });
  await h.client.reports.create('ses-acme', { title: 'Other report', formats: ['pdf'] });
  const list = vi.spyOn(h.client.reports, 'list');
  renderReports(`/reports?session=ses-acme&report=${first.id}`);
  await screen.findByText('Linked report');
  const callsBeforeDelete = list.mock.calls.length;

  const otherRow = screen.getByText('Other report').closest('tr')!;
  fireEvent.click(within(otherRow).getByRole('button', { name: 'Delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
  await waitFor(() => expect(screen.queryByText('Other report')).toBeNull());
  expect(screen.getByTestId('where').textContent).toBe(`/reports?session=ses-acme&report=${first.id}`);

  const callsBeforeLinkedDelete = list.mock.calls.length;
  expect(callsBeforeLinkedDelete).toBe(callsBeforeDelete + 1);
  const linkedRow = screen.getByText('Linked report').closest('tr')!;
  fireEvent.click(within(linkedRow).getByRole('button', { name: 'Delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
  await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/reports?session=ses-acme'));
  await waitFor(() => expect(screen.queryByText('Linked report')).toBeNull());
  expect(list.mock.calls.length).toBe(callsBeforeLinkedDelete + 1);
});

it('removes the report from its own session when another session is opened during the delete', async () => {
  const report = await h.client.reports.create('ses-acme', { title: 'Slow report', formats: ['pdf'] });
  const removeNow = h.client.reports.remove;
  let finish: () => void = () => undefined;
  vi.spyOn(h.client.reports, 'remove').mockImplementation(async (id) => {
    await new Promise<void>((resolve) => (finish = resolve));
    return removeNow(id);
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/reports?session=ses-acme']}>
        <Link to="/reports?session=ses-globex">Globex</Link>
        <Link to="/reports?session=ses-acme">Acme</Link>
        <ReportsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const row = (await screen.findByText('Slow report')).closest('tr')!;
  fireEvent.click(within(row).getByRole('button', { name: 'Delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
  await waitFor(() => expect(h.client.reports.remove).toHaveBeenCalledWith(report.id));
  await waitFor(() => expect(within(row).getByRole('button', { name: 'Delete' })).toBeDisabled());
  fireEvent.click(screen.getByRole('link', { name: 'Globex' }));
  await waitFor(() => expect(screen.queryByText('Slow report')).toBeNull());
  finish();
  await waitFor(() => expect(qc.getQueryState(['reports', 'ses-acme'])?.isInvalidated).toBe(true));
  fireEvent.click(screen.getByRole('link', { name: 'Acme' }));
  await waitFor(() => expect(screen.queryByText('Slow report')).toBeNull());
});

it('shows an error toast and keeps the report URL parameter when deleting fails', async () => {
  const report = await h.client.reports.create('ses-acme', { title: 'Locked report', formats: ['pdf'] });
  vi.spyOn(h.client.reports, 'remove').mockRejectedValueOnce(new Error('500'));
  renderReports(`/reports?session=ses-acme&report=${report.id}`);
  const row = (await screen.findByText('Locked report')).closest('tr')!;
  fireEvent.click(within(row).getByRole('button', { name: 'Delete' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
  await waitFor(() => expect(useToasts.getState().toasts.map((t) => t.title)).toContain('Could not delete the report.'));
  expect(screen.getByTestId('where').textContent).toBe(`/reports?session=ses-acme&report=${report.id}`);
});

it('spans all five columns when empty', async () => {
  const list = vi.spyOn(h.client.reports, 'list').mockResolvedValue([]);
  renderReports();
  await waitFor(() => expect(list).toHaveBeenCalled());
  const emptyCell = (await screen.findByText('No reports yet. Generate one from this session.')).closest('td')!;
  expect(emptyCell).toHaveAttribute('colspan', '5');
});

it('spans all five columns when reports fail to load', async () => {
  vi.spyOn(h.client.reports, 'list').mockRejectedValue(new Error('boom'));
  renderReports();
  const retry = await screen.findByRole('button', { name: 'Try again' });
  expect(retry.closest('td')).toHaveAttribute('colspan', '5');
});

it('puts Delete in the last cell with a 44px tap target on phones', async () => {
  await h.client.reports.create('ses-acme', { title: 'Phone report', formats: ['pdf'] });
  document.head.appendChild(mobileStyle);
  document.documentElement.classList.add('rc-phone');
  renderReports();
  const row = (await screen.findByText('Phone report')).closest('tr')!;
  const deleteBtn = within(row).getByRole('button', { name: 'Delete' });
  expect(row.lastElementChild).toContainElement(deleteBtn);
  const style = getComputedStyle(deleteBtn);
  expect(style.minHeight).toBe('44px');
  expect(style.minWidth).toBe('44px');
});

it.each([
  ['the URL names no session', '/reports', 'Busy'],
  ['the URL names one', '/reports?session=s-quiet', 'Quiet'],
  ['the named session does not exist', '/reports?session=gone', 'Busy'],
])('picks the session when %s', async (_, url, name) => {
  const [base] = await h.client.sessions.list();
  vi.spyOn(h.client.sessions, 'list').mockResolvedValue([
    { ...base!, id: 's-quiet', name: 'Quiet', findingsCount: 1 },
    { ...base!, id: 's-busy', name: 'Busy', findingsCount: 9 },
    { ...base!, id: 's-middle', name: 'Middle', findingsCount: 4 },
  ]);
  renderReports(url);
  expect(await screen.findByRole('heading', { name: `${base!.client} / ${name}` })).toBeInTheDocument();
});

it('lists the six most severe findings by severity and then by CVSS', async () => {
  const [base] = await h.client.findings.list('ses-acme');
  const finding = (title: string, severity: Severity, cvss: number): Finding => ({ ...base!, id: title, title, severity, cvss, status: 'verified' });
  vi.spyOn(h.client.findings, 'list').mockResolvedValue([
    finding('info', 'info', 10),
    finding('low', 'low', 9.9),
    finding('high 7', 'high', 7),
    finding('medium 5', 'medium', 5),
    finding('high 8', 'high', 8),
    finding('critical', 'critical', 6),
    finding('medium 6', 'medium', 6),
  ]);
  const { container } = renderReports();
  await screen.findByText('critical');
  expect([...container.querySelectorAll('.findline .ft')].map((e) => e.textContent)).toEqual([
    'critical', 'high 8', 'high 7', 'medium 6', 'medium 5', 'low',
  ]);
});

it('uses singular finding and target for a count of one', async () => {
  const [session] = await h.client.sessions.list();
  const [finding] = await h.client.findings.list('ses-acme');
  vi.spyOn(h.client.sessions, 'list').mockResolvedValue([{ ...session!, id: 'ses-acme', targets: ['10.0.0.1'] }]);
  vi.spyOn(h.client.findings, 'list').mockResolvedValue([{ ...finding!, status: 'verified', severity: 'high' }]);
  renderReports();
  expect(await screen.findByText('Prepared by REDCELL · 1 finding')).toBeInTheDocument();
  expect(
    screen.getByText('The assessment recorded 1 finding across 1 target, including 1 of critical or high severity that warrant prompt remediation.'),
  ).toBeInTheDocument();
});

it('omits the target clause when a session has no targets', async () => {
  const [session] = await h.client.sessions.list();
  const [base] = await h.client.findings.list('ses-acme');
  vi.spyOn(h.client.sessions, 'list').mockResolvedValue([{ ...session!, id: 'ses-acme', targets: [] }]);
  vi.spyOn(h.client.findings, 'list').mockResolvedValue([
    { ...base!, id: 'f1', status: 'verified', severity: 'high' },
    { ...base!, id: 'f2', status: 'verified', severity: 'medium' },
    { ...base!, id: 'f3', status: 'verified', severity: 'low' },
  ]);
  renderReports();
  expect(await screen.findByText('Prepared by REDCELL · 3 findings')).toBeInTheDocument();
  expect(
    screen.getByText('The assessment recorded 3 findings, including 1 of critical or high severity that warrant prompt remediation.'),
  ).toBeInTheDocument();
});
