import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type Finding } from '@redcell/api-client';
import { useUI } from '@/store/ui';
import { useToasts } from '@/components/ui/toast';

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
  useToasts.setState({ toasts: [] });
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
});

describe('ContextPanel evidence copy buttons', () => {
  const withEvidence: Finding = {
    id: 'RC-20',
    sessionId: 'ses-acme',
    title: 'Reflected XSS',
    severity: 'high',
    cvss: 7.5,
    location: '/search?q=1',
    status: 'verified',
    evidenceRequest: 'GET /search?q=<script>alert(1)</script> HTTP/1.1\nHost: example.com',
    evidenceResponse: 'HTTP/1.1 200 OK\n\n<script>alert(1)</script>',
    retestStatus: 'reproducible',
    retestEvidence: 'Still reflected in 200 OK body.',
    createdAt: '2026-12-29T00:00:00Z',
  };

  it('copies request, response and retest evidence verbatim', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    showWithFinding(withEvidence);

    const requestBtn = await screen.findByRole('button', { name: 'Copy request' });
    const responseBtn = screen.getByRole('button', { name: 'Copy response' });
    const retestBtn = screen.getByRole('button', { name: 'Copy retest evidence' });

    for (const btn of [requestBtn, responseBtn, retestBtn]) {
      expect(btn).toHaveClass('phone:min-h-[var(--rc-tap-min)]', 'phone:min-w-[var(--rc-tap-min)]');
    }

    fireEvent.click(requestBtn);
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith(withEvidence.evidenceRequest));
    expect(requestBtn).toHaveAccessibleName('Copied');

    fireEvent.click(responseBtn);
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith(withEvidence.evidenceResponse));
    expect(responseBtn).toHaveAccessibleName('Copied');

    fireEvent.click(retestBtn);
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith(withEvidence.retestEvidence));
    expect(retestBtn).toHaveAccessibleName('Copied');
  });

  it('shows a toast when copying fails', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    showWithFinding(withEvidence);

    const requestBtn = await screen.findByRole('button', { name: 'Copy request' });
    fireEvent.click(requestBtn);
    await waitFor(() => expect(useToasts.getState().toasts[0]?.title).toBe('Could not copy to clipboard'));
    expect(requestBtn).toHaveAccessibleName('Copy request');
  });

  it('resets copy feedback when switching to a finding with different evidence', async () => {
    const secondFinding: Finding = {
      ...withEvidence,
      id: 'RC-21',
      title: 'SQL injection',
      evidenceRequest: 'POST /login HTTP/1.1\nHost: example.com',
    };
    const base = createMockClient();
    h.client = {
      ...base,
      findings: { ...base.findings, list: async () => [withEvidence, secondFinding] },
    };
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    useUI.setState({ activeSessionId: 'ses-acme', activeRunId: null, selection: { type: 'finding', id: withEvidence.id } });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ContextPanel />
      </QueryClientProvider>,
    );

    const requestBtn = await screen.findByRole('button', { name: 'Copy request' });
    fireEvent.click(requestBtn);
    await waitFor(() => expect(requestBtn).toHaveAccessibleName('Copied'));

    act(() => useUI.setState({ selection: { type: 'finding', id: secondFinding.id } }));
    expect(await screen.findByRole('heading', { name: 'SQL injection' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copy request' })).toBeInTheDocument();
  });

  it('ignores a pending copy completion after switching findings', async () => {
    const secondFinding: Finding = {
      ...withEvidence,
      id: 'RC-22',
      title: 'Open redirect',
      evidenceRequest: 'GET /next?url=https://evil.example HTTP/1.1',
    };
    const base = createMockClient();
    h.client = {
      ...base,
      findings: { ...base.findings, list: async () => [withEvidence, secondFinding] },
    };
    let resolveCopy!: () => void;
    const writeText = vi.fn().mockImplementation(
      () => new Promise<void>((resolve) => {
        resolveCopy = resolve;
      }),
    );
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    useUI.setState({ activeSessionId: 'ses-acme', activeRunId: null, selection: { type: 'finding', id: withEvidence.id } });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <ContextPanel />
      </QueryClientProvider>,
    );

    const requestBtn = await screen.findByRole('button', { name: 'Copy request' });
    fireEvent.click(requestBtn);
    act(() => useUI.setState({ selection: { type: 'finding', id: secondFinding.id } }));
    expect(await screen.findByRole('heading', { name: 'Open redirect' })).toBeInTheDocument();

    await act(async () => {
      resolveCopy();
      await Promise.resolve();
    });
    expect(screen.getByRole('button', { name: 'Copy request' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Copied' })).toBeNull();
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
