import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type Finding } from '@redcell/api-client';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  useApi: () => h.client,
}));

import { ContextPanel } from './ContextPanel';

function showWithFinding(finding: Finding) {
  const base = createMockClient();
  h.client = {
    ...base,
    findings: { ...base.findings, list: async () => [finding] },
  };
  useUI.setState({ activeSessionId: 'ses-acme', activeRunId: null, selection: { type: 'finding', id: finding.id } });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ContextPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
});

describe('ContextPanel finding detail', () => {
  it('renders description and readable Fixed status', async () => {
    showWithFinding({
      id: 'RC-10',
      sessionId: 'ses-acme',
      title: 'Missing HSTS',
      severity: 'low',
      cvss: 3.7,
      location: 'https://example.com',
      status: 'fixed',
      description: 'HSTS header was added in nginx.',
      createdAt: '2026-12-29T00:00:00Z',
    });
    expect(await screen.findByText('HSTS header was added in nginx.')).toBeInTheDocument();
    expect(screen.getByText('Fixed')).toBeInTheDocument();
  });

  it('renders readable Accepted Risk status distinct from Dismissed', async () => {
    const { unmount } = showWithFinding({
      id: 'RC-11',
      sessionId: 'ses-acme',
      title: 'Server banner',
      severity: 'info',
      cvss: 0.0,
      location: '/',
      status: 'accepted_risk',
      createdAt: '2026-12-29T00:00:00Z',
    });
    const accepted = await screen.findByText('Accepted Risk');
    expect(accepted.parentElement).not.toHaveClass('line-through');
    unmount();

    showWithFinding({
      id: 'RC-12',
      sessionId: 'ses-acme',
      title: 'False positive',
      severity: 'info',
      cvss: 0.0,
      location: '/',
      status: 'dismissed',
      createdAt: '2026-12-29T00:00:00Z',
    });
    const dismissed = await screen.findByText('Dismissed');
    expect(dismissed.parentElement).toHaveClass('opacity-60', 'line-through');
  });

  it('shows a selected finding without buttons that do nothing', async () => {
    showWithFinding({
      id: 'RC-13',
      sessionId: 'ses-acme',
      title: 'SQL injection',
      severity: 'high',
      cvss: 8.1,
      location: '/login',
      status: 'candidate',
      remediation: 'Use bound parameters.',
      createdAt: '2026-12-29T00:00:00Z',
    });
    expect(await screen.findByRole('heading', { name: 'SQL injection' })).toBeInTheDocument();
    expect(screen.getByText('Use bound parameters.')).toBeInTheDocument();
    expect(screen.queryAllByRole('button')).toEqual([]);
  });

  it('preserves line breaks in remediation text', async () => {
    const steps = '1. Rotate keys.\n2. Patch the library.';
    showWithFinding({
      id: 'RC-14',
      sessionId: 'ses-acme',
      title: 'Outdated dependency',
      severity: 'medium',
      cvss: 5.5,
      location: '/api',
      status: 'candidate',
      remediation: steps,
      createdAt: '2026-12-29T00:00:00Z',
    });
    const remediation = await screen.findByText(/1\. Rotate keys\./);
    expect(remediation.textContent).toBe(steps);
    expect(remediation).toHaveClass('whitespace-pre-wrap');
  });
});

describe('ContextPanel default finding', () => {
  it('shows the most severe open finding, and a dismissed one only when selected', async () => {
    const base = createMockClient();
    const finding = (id: string, severity: Finding['severity'], status: Finding['status']): Finding => ({
      id, sessionId: 'ses-acme', title: id, severity, cvss: 5, location: '/', status,
      createdAt: '2026-12-29T00:00:00Z',
    });
    const list = [
      finding('Low open', 'low', 'verified'),
      finding('Dismissed critical', 'critical', 'dismissed'),
      finding('Fixed critical', 'critical', 'fixed'),
      finding('Open high', 'high', 'verified'),
    ];
    h.client = { ...base, findings: { ...base.findings, list: async () => list } };
    useUI.setState({ activeSessionId: 'ses-acme', activeRunId: null, selection: null as never });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ContextPanel />
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Open high')).toBeInTheDocument();
    act(() => useUI.setState({ selection: { type: 'finding', id: 'Dismissed critical' } }));
    expect(await screen.findByText('Dismissed critical')).toBeInTheDocument();
  });
});
