import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom';
import type { Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { sessionId: 'ses-1', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Recon' };
  const runs: Run[] = [
    { ...base, id: 'run-2', name: 'Retest', status: 'completed', startedAt: '2026-12-02T10:00:00Z', findingCount: 6, messageCount: 1 },
    { ...base, id: 'run-1', name: 'Full assessment', status: 'stopped', startedAt: '2026-12-01T09:00:00Z', findingCount: 0 },
  ];
  const other: Run[] = [
    { ...base, sessionId: 'ses-2', id: 'run-b1', name: 'Globex sweep', status: 'completed', startedAt: '2026-12-03T10:00:00Z' },
  ];
  const state = { active: 'run-2' };
  const setActiveRun = vi.fn(async (sessionId: string, runId: string) => {
    state.active = runId;
    return { id: sessionId, status: 'active', kind: 'general', activeRunId: runId };
  });
  const get = vi.fn(async (id: string) => ({
    id,
    status: 'active',
    kind: 'general',
    activeRunId: id === 'ses-2' ? 'run-b1' : state.active,
  }));
  const list = vi.fn(async (sessionId: string) => (sessionId === 'ses-2' ? other : runs));
  const toast = vi.fn();
  return { runs, state, setActiveRun, toast, list, api: { runs: { list }, sessions: { get, setActiveRun } } };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { useUI } from '@/store/ui';
import { useSession } from '@/features/hooks';
import { shortDateTime } from '@/lib/format';
import { RunSwitcher } from './RunSwitcher';
import { useConsoleRun } from './useConsoleRun';

let goBack: () => void = () => {};
let goTo: (to: string) => void = () => {};

function Console() {
  const { id = '' } = useParams();
  const { data: session, isFetching } = useSession(id);
  useConsoleRun(id, session, isFetching);
  const runId = useUI((s) => s.activeRunId);
  const location = useLocation();
  const navigate = useNavigate();
  goBack = () => navigate(-1);
  goTo = (to) => navigate(to);
  return (
    <>
      <RunSwitcher sessionId={id} currentRunId={runId} />
      <div data-testid="where">{location.pathname + location.search}</div>
    </>
  );
}

function renderSwitcher(url = '/sessions/ses-1') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/sessions/:id" element={<Console />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const where = () => screen.getByTestId('where').textContent;

describe('RunSwitcher', () => {
  beforeEach(() => {
    h.state.active = 'run-2';
    h.setActiveRun.mockClear();
    h.toast.mockClear();
    useUI.setState({ activeRunId: null, runReveal: null });
    h.list.mockImplementation(async (sessionId: string) => (sessionId === 'ses-2' ? [] : h.runs));
  });

  it('lists the session runs with status and counts and marks the selected one', async () => {
    renderSwitcher();
    const trigger = await screen.findByRole('button', { name: 'Run: Retest' });
    expect(trigger).toHaveAttribute('aria-haspopup', 'menu');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    const rows = screen.getAllByRole('menuitemradio');
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveAttribute('aria-checked', 'true');
    expect(rows[0]).toHaveTextContent('Completed');
    expect(rows[0]).toHaveTextContent('6 findings');
    expect(rows[1]).toHaveTextContent('Stopped');
    expect(rows[1]).not.toHaveTextContent('findings');
    expect(document.activeElement).toBe(rows[0]);
  });

  it('tells runs of the same day apart by their time', async () => {
    const early: Run = { ...h.runs[0]!, id: 'run-3', name: 'Early', startedAt: '2026-12-02T10:05:00Z' };
    const late: Run = { ...h.runs[0]!, id: 'run-4', name: 'Late', startedAt: '2026-12-02T10:35:00Z' };
    h.list.mockImplementation(async () => [late, early, ...h.runs]);
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    const row = (name: string) => screen.getByText(name).closest('button')!;
    expect(row('Early')).toHaveTextContent(shortDateTime(early.startedAt));
    expect(row('Late')).toHaveTextContent(shortDateTime(late.startedAt));
    expect(shortDateTime(early.startedAt)).not.toBe(shortDateTime(late.startedAt));
  });

  it('closes on Escape and returns focus to the trigger', async () => {
    renderSwitcher();
    const trigger = await screen.findByRole('button', { name: 'Run: Retest' });
    fireEvent.click(trigger);
    fireEvent.keyDown(screen.getAllByRole('menuitemradio')[0]!, { key: 'Escape' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(document.activeElement).toBe(trigger);
  });

  it('writes the shown run into the URL when the link has none', async () => {
    renderSwitcher();
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-2'));
    expect(useUI.getState().activeRunId).toBe('run-2');
    expect(h.setActiveRun).not.toHaveBeenCalled();
  });

  it('opens the run named in the URL and makes it the active run on the server', async () => {
    renderSwitcher('/sessions/ses-1?run=run-1');
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-1'));
    await waitFor(() => expect(h.setActiveRun).toHaveBeenCalledWith('ses-1', 'run-1'));
    expect(await screen.findByRole('button', { name: 'Run: Full assessment' })).toBeInTheDocument();
    expect(where()).toBe('/sessions/ses-1?run=run-1');
  });

  it('puts the chosen run in the URL and switches to it on the server and in the console', async () => {
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-1'));
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-1'));
    expect(h.setActiveRun).toHaveBeenCalledWith('ses-1', 'run-1');
  });

  it('goes back to the previous run with Back', async () => {
    renderSwitcher();
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-2'));
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-1'));
    await waitFor(() => expect(h.setActiveRun).toHaveBeenCalledTimes(1));
    act(() => goBack());
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-2'));
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-2'));
    await waitFor(() => expect(h.setActiveRun).toHaveBeenLastCalledWith('ses-1', 'run-2'));
  });

  it('keeps showing the chosen run when the server answers 409 because a run went live meanwhile', async () => {
    h.setActiveRun.mockRejectedValueOnce(new Error('409 Conflict on /sessions/ses-1/active-run'));
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(h.setActiveRun).toHaveBeenCalledWith('ses-1', 'run-1'));
    await new Promise((r) => setTimeout(r, 20));
    expect(h.toast).not.toHaveBeenCalled();
    expect(where()).toBe('/sessions/ses-1?run=run-1');
    expect(useUI.getState().activeRunId).toBe('run-1');
  });

  it('views a finished run without asking the server while another run is live', async () => {
    const live: Run = { ...h.runs[0]!, id: 'run-3', name: 'Night shift', status: 'running', startedAt: '2026-12-03T10:00:00Z' };
    h.state.active = 'run-3';
    h.list.mockImplementation(async (sessionId: string) => (sessionId === 'ses-2' ? [] : [live, ...h.runs]));
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Night shift' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-1'));
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-1'));
    expect(await screen.findByRole('button', { name: 'Run: Full assessment' })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 20));
    expect(h.setActiveRun).not.toHaveBeenCalled();
    expect(h.toast).not.toHaveBeenCalled();
  });

  it('opens a finished run from the URL as a view while another run is live', async () => {
    const live: Run = { ...h.runs[0]!, id: 'run-3', name: 'Night shift', status: 'paused', startedAt: '2026-12-03T10:00:00Z' };
    h.state.active = 'run-3';
    h.list.mockImplementation(async (sessionId: string) => (sessionId === 'ses-2' ? [] : [live, ...h.runs]));
    renderSwitcher('/sessions/ses-1?run=run-2');
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-2'));
    await screen.findByRole('button', { name: 'Run: Retest' });
    await new Promise((r) => setTimeout(r, 20));
    expect(h.setActiveRun).not.toHaveBeenCalled();
    expect(where()).toBe('/sessions/ses-1?run=run-2');
  });

  it('ignores a late failed switch from a session the operator has left', async () => {
    let fail: (err: Error) => void = () => {};
    h.setActiveRun.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(h.setActiveRun).toHaveBeenCalledWith('ses-1', 'run-1'));
    act(() => goTo('/sessions/ses-2'));
    await waitFor(() => expect(where()).toBe('/sessions/ses-2?run=run-b1'));
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-b1'));
    await act(async () => {
      fail(new Error('404 Not Found on /sessions/ses-1/active-run'));
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(h.toast).not.toHaveBeenCalled();
    expect(where()).toBe('/sessions/ses-2?run=run-b1');
    expect(useUI.getState().activeRunId).toBe('run-b1');
  });

  it('ignores a late successful switch from a session the operator has left', async () => {
    type Answer = Awaited<ReturnType<typeof h.setActiveRun>>;
    let done: (s: Answer) => void = () => {};
    h.setActiveRun.mockImplementationOnce(() => new Promise<Answer>((resolve) => (done = resolve)));
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(h.setActiveRun).toHaveBeenCalledWith('ses-1', 'run-1'));
    act(() => goTo('/sessions/ses-2'));
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-b1'));
    await act(async () => {
      h.state.active = 'run-1';
      done({ id: 'ses-1', status: 'active', kind: 'general', activeRunId: 'run-1' });
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(where()).toBe('/sessions/ses-2?run=run-b1');
    expect(useUI.getState().activeRunId).toBe('run-b1');
  });

  it('asks the chat to scroll back to the selected run when it is chosen again', async () => {
    renderSwitcher();
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-2'));
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getAllByRole('menuitemradio')[0]!);
    expect(useUI.getState().runReveal).toEqual({ runId: 'run-2', n: 1 });
    expect(where()).toBe('/sessions/ses-1?run=run-2');
    expect(h.setActiveRun).not.toHaveBeenCalled();
  });

  it('falls back to the active run when the URL names a run the server does not know', async () => {
    h.setActiveRun.mockRejectedValueOnce(new Error('404 Not Found on /sessions/ses-1/active-run'));
    renderSwitcher('/sessions/ses-1?run=run-gone');
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Could not switch to that run', 'error'));
    await waitFor(() => expect(where()).toBe('/sessions/ses-1?run=run-2'));
    expect(useUI.getState().activeRunId).toBe('run-2');
  });
});
