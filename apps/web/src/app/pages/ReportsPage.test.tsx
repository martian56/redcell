import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Link, MemoryRouter, useLocation, useNavigationType } from 'react-router-dom';
import { createMockClient, type ApiClient, type Finding, type Session, type Severity } from '@redcell/api-client';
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

it('keeps the default session when another session overtakes it and switches if it is deleted', async () => {
  function LocationProbe() {
    const location = useLocation();
    const navigationType = useNavigationType();
    return (
      <div data-testid="loc" data-nav={navigationType}>
        {location.pathname}
        {location.search}
      </div>
    );
  }

  const base = (await h.client.sessions.list())[0]!;
  let sessions: Session[] = [
    { ...base, id: 'ses-a', name: 'Alpha', client: 'Org A', findingsCount: 4 },
    { ...base, id: 'ses-b', name: 'Beta', client: 'Org B', findingsCount: 1 },
  ];
  vi.spyOn(h.client.sessions, 'list').mockImplementation(async () => [...sessions]);
  vi.spyOn(h.client.reports, 'list').mockImplementation(async () => []);
  vi.spyOn(h.client.findings, 'list').mockImplementation(async () => []);
  const createSpy = vi.spyOn(h.client.reports, 'create').mockImplementation(async (sessionId, input) => ({
    id: 'rep-new',
    sessionId,
    title: input.title,
    format: input.formats?.[0] ?? 'pdf',
    formats: input.formats ?? ['pdf'],
    status: 'generating',
    artifacts: {},
    createdAt: '2026-12-30T00:00:00Z',
  }));

  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/overview', '/reports']} initialIndex={1}>
        <ReportsPage />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(await screen.findByRole('heading', { level: 4, name: 'Org A / Alpha' })).toBeInTheDocument();
  await waitFor(() => expect(screen.getByTestId('loc')).toHaveTextContent('/reports?session=ses-a'));
  expect(screen.getByTestId('loc')).toHaveAttribute('data-nav', 'REPLACE');

  sessions = [
    { ...base, id: 'ses-a', name: 'Alpha', client: 'Org A', findingsCount: 4 },
    { ...base, id: 'ses-b', name: 'Beta', client: 'Org B', findingsCount: 12 },
  ];
  await act(async () => {
    await qc.invalidateQueries({ queryKey: ['sessions'] });
  });
  await waitFor(() => {
    const cached = qc.getQueryData<Session[]>(['sessions']);
    expect(cached?.find((s) => s.id === 'ses-b')?.findingsCount).toBe(12);
  });

  expect(screen.getByRole('heading', { level: 4, name: 'Org A / Alpha' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Session:\s*Alpha/i })).toBeInTheDocument();
  expect(screen.getByTestId('loc')).toHaveTextContent('/reports?session=ses-a');

  fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
  await waitFor(() => expect(createSpy).toHaveBeenCalledTimes(1));
  expect(createSpy).toHaveBeenCalledWith('ses-a', {
    title: 'Assessment of Alpha',
    formats: ['pdf', 'json', 'sarif'],
  });

  sessions = [{ ...base, id: 'ses-b', name: 'Beta', client: 'Org B', findingsCount: 12 }];
  await act(async () => {
    await qc.invalidateQueries({ queryKey: ['sessions'] });
  });

  expect(await screen.findByRole('heading', { level: 4, name: 'Org B / Beta' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Session:\s*Beta/i })).toBeInTheDocument();
  await waitFor(() => expect(screen.getByTestId('loc')).toHaveTextContent('/reports?session=ses-b'));
  expect(screen.getByTestId('loc')).toHaveAttribute('data-nav', 'REPLACE');
});

it('keeps a linked session the cached list does not know until a refresh answers', async () => {
  function Where() {
    return <div data-testid="where">{useLocation().search}</div>;
  }
  const base = (await h.client.sessions.list())[0]!;
  const alpha = { ...base, id: 'ses-a', name: 'Alpha', client: 'Org A' };
  vi.spyOn(h.client.sessions, 'list').mockImplementation(async () => [alpha]);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5_000 } } });
  qc.setQueryData(['sessions'], [alpha], { updatedAt: Date.now() - 1_000 });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/reports?session=ses-new']}>
        <ReportsPage />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole('button', { name: /Session:\s*Alpha/i })).toBeInTheDocument();
  expect(screen.getByTestId('where').textContent).toBe('?session=ses-new');

  await act(async () => {
    await qc.invalidateQueries({ queryKey: ['sessions'] });
  });
  await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?session=ses-a'));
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
