import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { sessionId: 'ses-1', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Recon' };
  const runs: Run[] = [
    { ...base, id: 'run-2', name: 'Retest', status: 'completed', startedAt: '2026-12-02T10:00:00Z', findingCount: 6, messageCount: 1 },
    { ...base, id: 'run-1', name: 'Full assessment', status: 'stopped', startedAt: '2026-12-01T09:00:00Z', findingCount: 0 },
  ];
  const setActiveRun = vi.fn(async (sessionId: string, runId: string) => ({ id: sessionId, activeRunId: runId }));
  const toast = vi.fn();
  return { runs, setActiveRun, toast, api: { runs: { list: vi.fn(async () => runs) }, sessions: { setActiveRun } } };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { useUI } from '@/store/ui';
import { RunSwitcher } from './RunSwitcher';

function renderSwitcher() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <RunSwitcher sessionId="ses-1" currentRunId="run-2" />
    </QueryClientProvider>,
  );
}

describe('RunSwitcher', () => {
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

  it('closes on Escape and returns focus to the trigger', async () => {
    renderSwitcher();
    const trigger = await screen.findByRole('button', { name: 'Run: Retest' });
    fireEvent.click(trigger);
    fireEvent.keyDown(screen.getAllByRole('menuitemradio')[0]!, { key: 'Escape' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(document.activeElement).toBe(trigger);
  });

  it('switches the active run on the server and in the console', async () => {
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(useUI.getState().activeRunId).toBe('run-1'));
    expect(h.setActiveRun).toHaveBeenCalledWith('ses-1', 'run-1');
  });

  it('shows the conflict and stays on the current run when the server answers 409', async () => {
    useUI.getState().setActiveRun('run-2');
    h.setActiveRun.mockRejectedValueOnce(new Error('409 Conflict on /sessions/ses-1/active-run'));
    renderSwitcher();
    fireEvent.click(await screen.findByRole('button', { name: 'Run: Retest' }));
    fireEvent.click(screen.getByText('Full assessment').closest('button')!);
    await waitFor(() => expect(h.toast).toHaveBeenCalled());
    expect(h.toast.mock.calls[0]![0]).toMatch(/already has a run in progress/);
    expect(useUI.getState().activeRunId).toBe('run-2');
  });
});
