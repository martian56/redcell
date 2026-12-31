import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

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
