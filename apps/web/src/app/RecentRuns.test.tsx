import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { RecentRun, Session } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Recon', startedAt: '2026-12-01T09:00:00Z' };
  const state: { runs: RecentRun[] } = { runs: [] };
  const sessions = [
    { id: 'ses-a', name: 'Acme external', activeRunId: 'run-live' },
    { id: 'ses-b', name: 'Globex internal', activeRunId: 'run-other' },
  ] as Session[];
  const recent = vi.fn(async (limit?: number) => state.runs.slice(0, limit));
  const setActiveRun = vi.fn(async (sessionId: string, runId: string) => ({ id: sessionId, activeRunId: runId }));
  return {
    base,
    state,
    recent,
    setActiveRun,
    api: { runs: { recent }, sessions: { list: vi.fn(async () => sessions), setActiveRun } },
  };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: vi.fn() }));

import { useUI } from '@/store/ui';
import { RECENT_RUNS_LIMIT, RecentRuns } from './RecentRuns';

function run(id: string, name: string, sessionId: string, sessionName: string, status: RecentRun['status']): RecentRun {
  return { ...h.base, id, name, sessionId, sessionName, status, lastActivityAt: '2026-12-01T10:00:00Z' };
}

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.pathname + location.search}</div>;
}

function renderRuns(consoleSessionId: string | null = null) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/overview']}>
        <RecentRuns consoleSessionId={consoleSessionId} />
        <Routes>
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('RecentRuns', () => {
  beforeEach(() => {
    h.recent.mockClear();
    h.setActiveRun.mockClear();
    useUI.setState({ activeRunId: null });
    h.state.runs = [
      run('run-live', 'Full web assessment', 'ses-a', 'Acme external', 'running'),
      run('run-wait', 'Auth retest', 'ses-b', 'Globex internal', 'paused'),
      run('run-done', 'Portal recon', 'ses-b', 'Globex internal', 'completed'),
      run('run-bad', 'Internal sweep', 'ses-a', 'Acme external', 'failed'),
      run('run-stop', 'Smoke', 'ses-a', 'Acme external', 'stopped'),
    ];
  });

  it('renders the rows in the order the server returns, with run and session names and status dots', async () => {
    renderRuns();
    expect(await screen.findByText('Recent runs')).toBeInTheDocument();
    const rows = screen.getAllByRole('button');
    expect(rows.map((r) => r.getAttribute('aria-label'))).toEqual([
      'Acme external, Full web assessment, Live',
      'Globex internal, Auth retest, Paused',
      'Globex internal, Portal recon, Completed',
      'Acme external, Internal sweep, Failed',
      'Acme external, Smoke, Stopped',
    ]);
    expect(rows.map((r) => r.className)).toEqual([
      'run live',
      'run paused',
      'run completed',
      'run failed',
      'run stopped',
    ]);
    expect(rows[0]).toHaveTextContent('Acme external Full web assessment');
    expect(rows[0]).toHaveAttribute('data-tip', 'Full web assessment in Acme external');
  });

  it('puts the session name before the run name and keeps the session readable when the run name is long', async () => {
    h.state.runs = [run('run-live', 'Review the login and password reset flow of the portal', 'ses-a', 'Acme external', 'running')];
    renderRuns();
    const row = await screen.findByRole('button');
    const parts = row.querySelector('.rt')!.children;
    expect(parts[0]).toHaveTextContent('Acme external');
    expect(parts[1]).toHaveTextContent('Review the login and password reset flow of the portal');
  });

  it('marks a run waiting for the operator and opens its question', async () => {
    h.state.runs = [
      {
        ...run('run-live', 'Full web assessment', 'ses-a', 'Acme external', 'running'),
        waitingForOperator: { messageId: 'msg-q', askedAt: '2026-12-01T10:00:00Z', question: 'Raise to full?' },
      },
      run('run-done', 'Portal recon', 'ses-b', 'Globex internal', 'completed'),
    ];
    renderRuns();
    const row = await screen.findByRole('button', { name: 'Acme external, Full web assessment, Waiting for you' });
    expect(row).toHaveClass('run', 'live', 'waiting');
    expect(row).toHaveTextContent('Waiting');
    expect(row).toHaveAttribute('data-tip', 'Full web assessment is waiting for your answer');
    expect(screen.getByRole('button', { name: /Portal recon/ })).not.toHaveClass('waiting');
    fireEvent.click(row);
    expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-a?run=run-live&ask=msg-q');
  });

  it('marks a run waiting for approval and links to the approval', async () => {
    h.state.runs = [
      {
        ...run('run-live', 'Full web assessment', 'ses-a', 'Acme external', 'running'),
        waitingForOperator: {
          kind: 'approval',
          messageId: null,
          askedAt: '2026-12-01T10:00:00Z',
          question: '',
          eventId: 'ie-9',
          toolName: 'shell_exec',
          pendingCount: 1,
        },
      },
    ];
    renderRuns();
    const row = await screen.findByRole('button', { name: 'Acme external, Full web assessment, Waiting for approval' });
    expect(row).toHaveClass('run', 'live', 'waiting');
    expect(row).toHaveAttribute('data-tip', 'Full web assessment is waiting for approval');
    fireEvent.click(row);
    expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-a?run=run-live&approve=ie-9');
  });

  it('asks the server for the sidebar limit and never shows more', async () => {
    h.state.runs = Array.from({ length: 12 }, (_, i) => run(`run-${i}`, `Run ${i}`, 'ses-a', 'Acme external', 'completed'));
    h.recent.mockImplementation(async () => h.state.runs);
    renderRuns();
    await screen.findByText('Recent runs');
    expect(h.recent).toHaveBeenCalledWith(RECENT_RUNS_LIMIT);
    expect(screen.getAllByRole('button')).toHaveLength(RECENT_RUNS_LIMIT);
    h.recent.mockImplementation(async (limit?: number) => h.state.runs.slice(0, limit));
  });

  it('marks the run the console is showing as current', async () => {
    useUI.setState({ activeRunId: 'run-done' });
    renderRuns('ses-b');
    const current = await screen.findByRole('button', { name: /Portal recon/ });
    expect(current).toHaveClass('on');
    expect(current).toHaveAttribute('aria-current', 'page');
    expect(screen.getAllByRole('button').filter((b) => b.classList.contains('on'))).toHaveLength(1);
  });

  it('does not mark a run when the console shows another session', async () => {
    useUI.setState({ activeRunId: 'run-done' });
    renderRuns('ses-a');
    await screen.findByText('Recent runs');
    expect(screen.getAllByRole('button').filter((b) => b.classList.contains('on'))).toHaveLength(0);
  });

  it('opens the clicked run through the URL so the console can show it', async () => {
    renderRuns();
    fireEvent.click(await screen.findByRole('button', { name: /Portal recon/ }));
    expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-b?run=run-done');
    fireEvent.click(screen.getByRole('button', { name: /Internal sweep/ }));
    expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-a?run=run-bad');
    expect(h.setActiveRun).not.toHaveBeenCalled();
  });

  it('keeps the other console parameters when the run is in the session on screen', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/sessions/ses-a?run=run-live&tab=findings']}>
          <RecentRuns consoleSessionId="ses-a" />
          <Routes>
            <Route path="*" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: /Smoke/ }));
    await waitFor(() =>
      expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-a?run=run-stop&tab=findings'),
    );
  });

  it('asks the chat to scroll back when the run already on screen is clicked again', async () => {
    useUI.setState({ activeRunId: 'run-live', runReveal: null });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/sessions/ses-a?run=run-live']}>
          <RecentRuns consoleSessionId="ses-a" />
          <Routes>
            <Route path="*" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const current = await screen.findByRole('button', { name: /Full web assessment/ });
    fireEvent.click(current);
    expect(useUI.getState().runReveal).toEqual({ runId: 'run-live', n: 1 });
    fireEvent.click(current);
    expect(useUI.getState().runReveal).toEqual({ runId: 'run-live', n: 2 });
    expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-a?run=run-live');
    expect(h.setActiveRun).not.toHaveBeenCalled();
  });

  it('renders nothing when there are no runs', async () => {
    h.state.runs = [];
    renderRuns();
    await waitFor(() => expect(h.recent).toHaveBeenCalled());
    expect(screen.queryByText('Recent runs')).not.toBeInTheDocument();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });
});
