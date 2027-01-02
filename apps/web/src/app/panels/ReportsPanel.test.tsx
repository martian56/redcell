import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient } from '@redcell/api-client';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({
  useApi: () => h.client,
  fileDownloadUrl: (id: string) => `/api/v1/files/${id}`,
}));

import { ReportsPanel } from './ReportsPanel';

const DEFAULT_TITLE = 'ACME External Q3 - Penetration Test Report';

function renderReports() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ReportsPanel />
    </QueryClientProvider>,
  );
}

describe('ReportsPanel', () => {
  beforeEach(() => {
    h.client = createMockClient();
    useUI.setState({ activeSessionId: 'ses-acme' });
  });

  it('suggests the default title for the demo session', async () => {
    renderReports();

    expect(await screen.findByPlaceholderText(DEFAULT_TITLE)).toBeInTheDocument();
  });

  it('sends the suggested title when the title input is empty', async () => {
    const createSpy = vi.spyOn(h.client.reports, 'create');
    renderReports();

    await screen.findByPlaceholderText(DEFAULT_TITLE);
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }));

    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith('ses-acme', {
        title: DEFAULT_TITLE,
        formats: ['pdf', 'json', 'sarif'],
      }),
    );
  });

  it('trims a typed title and clears the input after generating', async () => {
    const createSpy = vi.spyOn(h.client.reports, 'create');
    renderReports();

    const input = (await screen.findByPlaceholderText(DEFAULT_TITLE)) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '  Custom Title  ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }));

    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith('ses-acme', {
        title: 'Custom Title',
        formats: ['pdf', 'json', 'sarif'],
      }),
    );
    await waitFor(() => expect(input.value).toBe(''));
  });

  it('sends only pdf when json and sarif are toggled off', async () => {
    const createSpy = vi.spyOn(h.client.reports, 'create');
    renderReports();

    await screen.findByPlaceholderText(DEFAULT_TITLE);
    fireEvent.click(screen.getByRole('button', { name: 'json' }));
    fireEvent.click(screen.getByRole('button', { name: 'sarif' }));
    fireEvent.click(screen.getByRole('button', { name: 'Generate' }));

    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith('ses-acme', {
        title: DEFAULT_TITLE,
        formats: ['pdf'],
      }),
    );
  });

  it('disables Generate when every format is toggled off', async () => {
    renderReports();

    await screen.findByPlaceholderText(DEFAULT_TITLE);
    fireEvent.click(screen.getByRole('button', { name: 'pdf' }));
    fireEvent.click(screen.getByRole('button', { name: 'json' }));
    fireEvent.click(screen.getByRole('button', { name: 'sarif' }));

    expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
  });
});
