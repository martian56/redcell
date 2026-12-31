import { beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation, useNavigationType } from 'react-router-dom';
import { createMockClient, type ApiClient, type Session } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client, fileDownloadUrl: () => '#' }));

import { ReportsPage } from './ReportsPage';

beforeEach(() => {
  h.client = createMockClient();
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
