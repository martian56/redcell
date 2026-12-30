import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Finding } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  api: {
    findings: {
      create: vi.fn(),
      update: vi.fn(),
      history: vi.fn(async () => []),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { FindingFormDialog } from './FindingFormDialog';

const sample: Finding = {
  id: 'RC-1',
  sessionId: 'ses-1',
  runId: null,
  title: 'SQL injection',
  severity: 'high',
  cvss: 8.2,
  cvssVector: null,
  cwe: 'CWE-89',
  location: '/search',
  status: 'candidate',
  description: 'Initial description',
  remediation: 'Use parameterized queries',
  createdAt: '2026-12-29T00:00:00Z',
};

function show(props: Parameters<typeof FindingFormDialog>[0]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <FindingFormDialog {...props} />
    </QueryClientProvider>,
  );
}

describe('FindingFormDialog', () => {
  it('validates required title and CVSS range in create mode', async () => {
    h.api.findings.create.mockReset();
    show({ open: true, onClose: vi.fn(), sessionId: 'ses-1' });

    expect(screen.getByRole('dialog', { name: 'New finding' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: '   ' } });
    fireEvent.change(screen.getByLabelText('CVSS score'), { target: { value: '11.5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    expect(await screen.findByText('Enter a finding title.')).toBeInTheDocument();
    expect(screen.getByText('Enter a CVSS score from 0.0 to 10.0.')).toBeInTheDocument();
    expect(h.api.findings.create).not.toHaveBeenCalled();
  });

  it('creates a finding and closes on success', async () => {
    const onClose = vi.fn();
    const onSaved = vi.fn();
    h.api.findings.create.mockResolvedValueOnce({ ...sample, id: 'RC-2', title: 'Missing HSTS' });
    show({ open: true, onClose, onSaved, sessionId: 'ses-1' });

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: '  Missing HSTS  ' } });
    fireEvent.change(screen.getByLabelText('CVSS score'), { target: { value: '5.5' } });
    fireEvent.change(screen.getByLabelText('Location'), { target: { value: 'https://example.com' } });
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'No HSTS header.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    await waitFor(() =>
      expect(h.api.findings.create).toHaveBeenCalledWith('ses-1', {
        title: 'Missing HSTS',
        severity: 'medium',
        cvss: 5.5,
        cvssVector: null,
        cwe: null,
        location: 'https://example.com',
        description: 'No HSTS header.',
        remediation: null,
      }),
    );
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(onSaved).toHaveBeenCalledTimes(1);
  });

  it('prepopulates edit mode and sends only changed editable fields with explicit nulls', async () => {
    const onClose = vi.fn();
    h.api.findings.update.mockResolvedValueOnce({
      ...sample,
      title: 'Blind SQL injection',
      description: null,
    });
    show({ open: true, onClose, sessionId: 'ses-1', finding: sample });

    expect(screen.getByRole('dialog', { name: 'Edit finding' })).toBeInTheDocument();
    expect(screen.getByLabelText('Title')).toHaveValue('SQL injection');
    expect(screen.getByLabelText('CVSS score')).toHaveValue('8.2');

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Blind SQL injection' } });
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() =>
      expect(h.api.findings.update).toHaveBeenCalledWith('RC-1', {
        title: 'Blind SQL injection',
        description: null,
      }),
    );
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });

  it('shows API error messages and sets aria-busy while pending', async () => {
    let rejectFn!: (err: unknown) => void;
    h.api.findings.create.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectFn = reject;
        }),
    );
    show({ open: true, onClose: vi.fn(), sessionId: 'ses-1' });

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Rate limit missing' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    const savingBtn = await screen.findByRole('button', { name: 'Saving...' });
    expect(savingBtn).toBeDisabled();
    expect(savingBtn).toHaveAttribute('aria-busy', 'true');

    rejectFn(Object.assign(new Error('422 Unprocessable Entity'), { status: 422, detail: 'Bad CVSS value' }));
    expect(await screen.findByText('Bad CVSS value')).toBeInTheDocument();
  });

  it('points at the vector when the API refuses it without a readable reason', async () => {
    h.api.findings.create.mockRejectedValueOnce(
      Object.assign(new Error('422 Unprocessable Entity'), { status: 422, detail: undefined }),
    );
    show({ open: true, onClose: vi.fn(), sessionId: 'ses-1' });

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'RCE' } });
    fireEvent.change(screen.getByLabelText('CVSS vector'), { target: { value: 'CVSS:4.0/AV:N' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    expect(await screen.findByText(/Check the CVSS vector/)).toBeInTheDocument();
  });

  it('omits untouched description and remediation even when they have surrounding whitespace', async () => {
    const onClose = vi.fn();
    const spaced: Finding = {
      ...sample,
      description: '  Keep spacing\n',
      remediation: 'Keep trailing newline\n',
    };
    h.api.findings.update.mockResolvedValueOnce({ ...spaced, title: 'Renamed' });
    show({ open: true, onClose, sessionId: 'ses-1', finding: spaced });

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Renamed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() =>
      expect(h.api.findings.update).toHaveBeenCalledWith('RC-1', {
        title: 'Renamed',
      }),
    );
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });

  it('invalidates session caches after updating a finding', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const spy = vi.spyOn(qc, 'invalidateQueries');
    h.api.findings.update.mockResolvedValueOnce({ ...sample, severity: 'critical' });
    render(
      <QueryClientProvider client={qc}>
        <FindingFormDialog open onClose={vi.fn()} sessionId="ses-1" finding={sample} />
      </QueryClientProvider>,
    );

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Escalated SQLi' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith({ queryKey: ['findings', 'ses-1'] });
      expect(spy).toHaveBeenCalledWith({ queryKey: ['finding-history', 'RC-1'] });
      expect(spy).toHaveBeenCalledWith({ queryKey: ['sessions'] });
      expect(spy).toHaveBeenCalledWith({ queryKey: ['session', 'ses-1'] });
    });
  });

  it.each([
    ['8.25', 8.2],
    ['8.35', 8.3],
    ['7.25', 7.2],
    ['5.44', 5.4],
    ['5.46', 5.5],
    ['0.0', 0],
    ['10.0', 10],
  ])('rounds CVSS %s to %s using half-to-even parity', async (raw, expected) => {
    h.api.findings.create.mockReset();
    h.api.findings.create.mockResolvedValueOnce({ ...sample, id: 'RC-round', cvss: expected });
    show({ open: true, onClose: vi.fn(), sessionId: 'ses-1' });

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: `CVSS ${raw}` } });
    fireEvent.change(screen.getByLabelText('CVSS score'), { target: { value: raw } });
    fireEvent.click(screen.getByRole('button', { name: 'Create finding' }));

    await waitFor(() =>
      expect(h.api.findings.create).toHaveBeenCalledWith(
        'ses-1',
        expect.objectContaining({ cvss: expected }),
      ),
    );
  });
});
