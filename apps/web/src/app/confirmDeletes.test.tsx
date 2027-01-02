import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { Finding, Session } from '@redcell/api-client';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => {
  const mutation = () => ({ mutate: vi.fn(), mutateAsync: vi.fn(async (_v?: unknown) => undefined), isPending: false });
  return {
    findings: [] as unknown[],
    removeServer: mutation(),
    removeProxy: mutation(),
    removeSession: mutation(),
    removeReport: mutation(),
    removeFile: mutation(),
    merge: mutation(),
    other: mutation(),
  };
});

vi.mock('@/features/hooks', async (original) => {
  const actual = await original<Record<string, unknown>>();
  const stubs: Record<string, unknown> = {};
  for (const name of Object.keys(actual)) stubs[name] = () => ({ ...h.other, data: undefined, isLoading: false });
  return {
    ...stubs,
    useServer: () => ({ data: { id: 'srv-1', name: 'Attack box', host: '10.0.0.5', port: 22, status: 'connected', roles: [] } }),
    useRemoveServer: () => h.removeServer,
    useProxyById: () => ({ data: { id: 'px-1', label: 'Exit node', type: 'socks5', host: '10.0.0.6', port: 1080, status: 'healthy' } }),
    useRemoveProxy: () => h.removeProxy,
    useDeleteSession: () => h.removeSession,
    useReports: () => ({
      data: [{ id: 'rep-1', title: 'Final report', status: 'ready', artifacts: {}, createdAt: '2026-12-01T09:00:00Z' }],
    }),
    useDeleteReport: () => h.removeReport,
    useFiles: () => ({
      data: [{ id: 'f-1', filename: 'app.apk', kind: 'assessment', size: 10, createdAt: '2026-12-01T09:00:00Z' }],
    }),
    useDeleteFile: () => h.removeFile,
    useFindings: () => ({ data: h.findings }),
    useMergeFindings: () => h.merge,
  };
});
vi.mock('@/lib/api', () => ({
  useApi: () => ({ files: { downloadUrl: () => '#' } }),
  fileDownloadUrl: () => '#',
}));
vi.mock('./pages/PageShell', () => ({
  PageShell: ({ actions, children }: { actions?: ReactNode; children: ReactNode }) => (
    <div>
      {actions}
      {children}
    </div>
  ),
}));

import { ProxyDetailPage } from './pages/ProxyDetailPage';
import { ServerDetailPage } from './pages/ServerDetailPage';
import { SessionRow } from './pages/shared';
import { FilesPanel } from './panels/FilesPanel';
import { FindingsPanel } from './panels/FindingsPanel';
import { ReportsPanel } from './panels/ReportsPanel';

const show = (ui: ReactNode) => render(<MemoryRouter>{ui}</MemoryRouter>);
const inDialog = (name: string) => within(screen.getByRole('dialog')).getByRole('button', { name });

const session = {
  id: 'ses-1', name: 'Acme web', client: 'Acme', kind: 'network', status: 'active', scope: [], targets: [],
  createdAt: '2026-12-01T09:00:00Z', noiseProfile: 'balanced', interceptionMode: 'autonomous', findingsCount: 0,
  severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 }, servers: [],
} as unknown as Session;

const finding = (id: string, title: string, location: string) =>
  ({ id, title, location, severity: 'high', status: 'candidate', cwe: 'CWE-89' }) as unknown as Finding;

beforeEach(() => {
  vi.clearAllMocks();
  useUI.setState({ activeSessionId: 'ses-1' });
  h.findings = [];
});

describe('deletes ask first', () => {
  const cases = [
    {
      what: 'a server', ui: <ServerDetailPage />, open: () => screen.getByRole('button', { name: 'Delete' }),
      says: 'Delete "Attack box"? Its saved SSH credentials are removed too. This cannot be undone.',
      call: h.removeServer.mutateAsync, id: 'srv-1',
    },
    {
      what: 'a proxy', ui: <ProxyDetailPage />, open: () => screen.getByRole('button', { name: 'Delete' }),
      says: 'Delete "Exit node"? This cannot be undone.', call: h.removeProxy.mutateAsync, id: 'px-1',
    },
    {
      what: 'a session', ui: <table><tbody><SessionRow s={session} onOpen={vi.fn()} /></tbody></table>,
      open: () => screen.getByRole('button', { name: 'Delete Acme web' }),
      says: 'Delete session "Acme web"? Its runs, findings, files and reports are deleted too. This cannot be undone.',
      call: h.removeSession.mutate, id: 'ses-1',
    },
    {
      what: 'a report', ui: <ReportsPanel />, open: () => document.querySelector('[data-tip="Delete report"]')!,
      says: 'Delete "Final report"? This cannot be undone.', call: h.removeReport.mutate, id: 'rep-1',
    },
    {
      what: 'a file', ui: <FilesPanel />, open: () => document.querySelector('[data-tip="Delete file"]')!,
      says: 'Delete "app.apk"? This cannot be undone.', call: h.removeFile.mutate, id: 'f-1',
    },
  ];

  it.each(cases)('before removing $what', async ({ ui, open, says, call, id }) => {
    show(ui);
    fireEvent.click(open());
    expect(screen.getByRole('dialog')).toHaveTextContent(says);
    expect(inDialog('Cancel')).toHaveFocus();
    fireEvent.click(inDialog('Cancel'));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(call).not.toHaveBeenCalled();

    fireEvent.click(open());
    fireEvent.click(inDialog('Delete'));
    await waitFor(() => expect(call).toHaveBeenCalledTimes(1));
    expect(call).toHaveBeenCalledWith(id);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('merging findings', () => {
  it('lists what is kept and what is dismissed before it merges', () => {
    h.findings = [
      finding('F-1', 'SQL injection in login', 'http://acme.test/login'),
      finding('F-2', 'Login SQL injection', 'http://acme.test/login'),
      finding('F-3', 'Open redirect', 'http://acme.test/out'),
    ];
    show(<FindingsPanel />);
    fireEvent.click(screen.getByRole('button', { name: 'Merge 1' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('Keep F-1 "SQL injection in login" at http://acme.test/login and dismiss these as duplicates of it?');
    expect(within(dialog).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'F-2 "Login SQL injection"http://acme.test/login',
    ]);
    expect(h.merge.mutate).not.toHaveBeenCalled();
    fireEvent.click(inDialog('Merge 1'));
    expect(h.merge.mutate).toHaveBeenCalledWith({ primaryId: 'F-1', duplicateIds: ['F-2'] });
  });
});
