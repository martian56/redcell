import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type { Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { sessionId: 'ses-1', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Exploitation' };
  const runs = [
    { ...base, id: 'run-2', name: 'Retest', status: 'running', startedAt: '2026-12-02T10:00:00Z' },
    { ...base, id: 'run-1', name: 'Full assessment', status: 'completed', startedAt: '2026-12-01T09:00:00Z' },
  ] as Run[];
  const pause = { mutate: vi.fn(), isPending: false };
  const resume = { mutate: vi.fn(), isPending: false };
  const stop = { mutate: vi.fn(), isPending: false };
  return { runs, pause, resume, stop, stopping: [] as string[], kind: 'general' };
});

vi.mock('@/features/hooks', () => ({
  useSession: () => ({
    data: { id: 'ses-1', name: 'Acme', client: '', kind: h.kind, status: 'active', activeRunId: 'run-2', servers: [] },
  }),
  useRuns: () => ({ data: h.runs }),
  useRun: (id: string | null) => ({ data: h.runs.find((r) => r.id === id) }),
  useElapsed: () => 0,
  useModelFacts: () => undefined,
  useRunControls: () => ({ pause: h.pause, resume: h.resume, stop: h.stop, stopping: h.stopping }),
  useCoverageStats: () => ({ data: undefined }),
  useEngagementMemories: () => ({ data: undefined }),
  useStartSession: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));
vi.mock('./RunSwitcher', () => ({
  RunSwitcher: ({ currentRunId }: { currentRunId: string | null }) => <span data-testid="switcher">{currentRunId}</span>,
  runStatusWord: (s: string) => s,
}));
vi.mock('./NewRunDialog', () => ({ NewRunDialog: () => null }));

import { useUI } from '@/store/ui';
import { ConsoleHeader } from './ConsoleHeader';

function renderHeader() {
  return render(
    <MemoryRouter>
      <ConsoleHeader sessionId="ses-1" />
    </MemoryRouter>,
  );
}

describe('ConsoleHeader run selection', () => {
  beforeEach(() => {
    h.pause.mutate.mockClear();
    h.resume.mutate.mockClear();
    h.stop.mutate.mockClear();
  });
  afterEach(() => {
    h.stopping = [];
    h.kind = 'general';
    h.runs[0]!.costUsd = 0;
    useUI.setState({ activeRunId: null });
  });

  it('shows the phase in words that fit the session type', () => {
    useUI.setState({ activeRunId: 'run-2' });
    const { unmount } = renderHeader();
    expect(screen.getByText('Exploitation')).toBeInTheDocument();
    unmount();
    h.kind = 'code';
    renderHeader();
    expect(screen.getByText('Review')).toBeInTheDocument();
    expect(screen.queryByText('Exploitation')).toBeNull();
  });

  it('shows the run picked in the URL while the live run keeps the controls', () => {
    useUI.setState({ activeRunId: 'run-1' });
    renderHeader();
    expect(screen.getByTestId('switcher')).toHaveTextContent('run-1');
    expect(screen.getByText('completed')).toBeInTheDocument();
    const pause = screen.getByRole('button', { name: 'Pause live run' });
    expect(pause).toHaveAttribute('data-tip', 'Acts on the live run, Retest, not the run you are viewing');
    fireEvent.click(pause);
    expect(h.pause.mutate).toHaveBeenCalledWith('run-2');
    fireEvent.click(screen.getByRole('button', { name: 'Stop live run' }));
    expect(h.stop.mutate).toHaveBeenCalledWith('run-2');
    expect(screen.queryByRole('button', { name: 'Resume' })).toBeNull();
  });

  it.each([
    [0.004, 'under $0.01'],
    [0, '$0.00'],
    [6.814, '$6.81'],
  ])('shows a cost of %s as %s', (costUsd, text) => {
    h.runs[0]!.costUsd = costUsd;
    useUI.setState({ activeRunId: 'run-2' });
    renderHeader();
    expect(screen.getAllByText(text, { exact: false })).not.toHaveLength(0);
  });

  it('names the menu with the report, panels and layout', () => {
    renderHeader();
    expect(screen.getByRole('button', { name: 'Report, panels and layout' })).toHaveAttribute('aria-haspopup', 'listbox');
  });

  it('keeps the plain controls when the live run is the one on screen', () => {
    useUI.setState({ activeRunId: 'run-2' });
    renderHeader();
    expect(screen.getByTestId('switcher')).toHaveTextContent('run-2');
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
    expect(h.pause.mutate).toHaveBeenCalledWith('run-2');
    expect(screen.getByRole('button', { name: 'Stop' })).not.toHaveAttribute('data-tip');
  });

  it('says the run is stopping until it has stopped', () => {
    h.stopping = ['run-2'];
    useUI.setState({ activeRunId: 'run-2' });
    const view = renderHeader();
    expect(screen.getByRole('button', { name: 'Stopping' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Pause' })).toBeDisabled();
    view.unmount();
    useUI.setState({ activeRunId: 'run-1' });
    renderHeader();
    expect(screen.getByRole('button', { name: 'Stopping live run' })).toBeDisabled();
  });

  it('shows Pause and Stop as named icons on a phone, where the text does not fit', () => {
    useUI.setState({ activeRunId: 'run-2' });
    renderHeader();
    for (const name of ['Pause', 'Stop']) {
      const button = screen.getByRole('button', { name });
      expect(button).toHaveAttribute('aria-label', name);
      expect(button.querySelector('svg.btn-phone-icon')).not.toBeNull();
      expect(screen.getByText(name)).toHaveClass('mobile-hide');
    }
  });

  it('falls back to the server active run when the selection belongs to no run of this session', () => {
    useUI.setState({ activeRunId: 'run-elsewhere' });
    renderHeader();
    expect(screen.getByTestId('switcher')).toHaveTextContent('run-2');
  });
});
