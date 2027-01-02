import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import type { Run } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { sessionId: 'ses-1', elapsedSec: 0, tokens: 0, costUsd: 0, model: 'm', phase: 'Exploitation' };
  const wait = { messageId: 'msg-q', askedAt: '2026-12-02T10:05:00Z', question: 'Raise to full?' };
  const approvalWait = {
    kind: 'approval' as const,
    messageId: null,
    askedAt: '2026-12-02T10:05:00Z',
    question: '',
    eventId: 'ie-1',
    toolName: 'shell_exec',
    pendingCount: 1,
  };
  const state: { runs: Run[] } = { runs: [] };
  const make = (waiting: boolean | 'approval') =>
    [
      {
        ...base,
        id: 'run-2',
        name: 'Retest',
        status: 'running',
        startedAt: '2026-12-02T10:00:00Z',
        waitingForOperator: waiting === 'approval' ? approvalWait : waiting ? wait : null,
      },
      { ...base, id: 'run-1', name: 'Full assessment', status: 'completed', startedAt: '2026-12-01T09:00:00Z' },
    ] as Run[];
  const ctl = () => ({ mutate: vi.fn(), isPending: false });
  return {
    state,
    make,
    controls: { pause: ctl(), resume: ctl(), stop: ctl(), stopping: [] },
    mobile: { on: false },
    openPanel: vi.fn(() => true),
  };
});

vi.mock('@/features/hooks', () => ({
  useSession: () => ({
    data: { id: 'ses-1', name: 'Acme', client: '', kind: 'general', status: 'active', activeRunId: 'run-2', servers: [] },
  }),
  useRuns: () => ({ data: h.state.runs }),
  useRun: (id: string | null) => ({ data: h.state.runs.find((r) => r.id === id) }),
  useElapsed: () => 0,
  useModelFacts: () => undefined,
  useRunControls: () => h.controls,
  useCoverageStats: () => ({ data: undefined }),
  useEngagementMemories: () => ({ data: undefined }),
  useStartSession: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));
vi.mock('./RunSwitcher', () => ({
  RunSwitcher: () => null,
  runStatusWord: (s: string) => s,
}));
vi.mock('./NewRunDialog', () => ({ NewRunDialog: () => null }));
vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.mobile.on }));
vi.mock('@/lib/popout', async (orig) => ({
  ...(await orig<typeof import('@/lib/popout')>()),
  openPanelWindow: h.openPanel,
}));

import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';
import { ConsoleHeader } from './ConsoleHeader';

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.pathname + location.search}</div>;
}

function renderHeader() {
  return render(
    <MemoryRouter initialEntries={['/sessions/ses-1?run=run-2']}>
      <ConsoleHeader sessionId="ses-1" />
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('ConsoleHeader waiting for the operator', () => {
  beforeEach(() => {
    h.mobile.on = false;
    document.title = 'REDCELL';
    useUI.setState({ activeSessionId: 'ses-1', activeRunId: 'run-2', questionFocus: null, approvalFocus: null });
  });
  afterEach(() => {
    document.title = 'REDCELL';
    useUI.setState({ activeRunId: null, activeSessionId: null, questionFocus: null, approvalFocus: null });
  });

  it('shows the phase while the run works', () => {
    h.state.runs = h.make(false);
    renderHeader();
    expect(screen.getByText('Exploitation')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /waiting for your answer/i })).toBeNull();
  });

  it('replaces the phase with a waiting status that opens the question in Chat', () => {
    h.state.runs = h.make(true);
    const reveal = vi.spyOn(useWorkspace.getState(), 'revealPanel');
    useWorkspace.setState({ revealPanel: reveal });
    renderHeader();
    expect(screen.queryByText('Exploitation')).toBeNull();
    const pill = screen.getByRole('button', { name: /waiting for your answer/i });
    expect(pill).toHaveTextContent('Waiting for you');
    expect(pill).toHaveClass('pill', 'waiting');
    fireEvent.click(pill);
    expect(reveal).toHaveBeenCalledWith('chat');
    expect(useUI.getState().questionFocus).toMatchObject({ messageId: 'msg-q' });
  });

  it('switches to the Chat tab on the phone layout', () => {
    h.mobile.on = true;
    h.state.runs = h.make(true);
    renderHeader();
    fireEvent.click(screen.getByRole('button', { name: /waiting for your answer/i }));
    expect(screen.getByTestId('where')).toHaveTextContent('/sessions/ses-1?run=run-2&tab=chat');
    expect(useUI.getState().questionFocus).toMatchObject({ messageId: 'msg-q' });
  });

  it('sends the question to the Chat window when Chat is popped out', () => {
    h.state.runs = h.make(true);
    useWorkspace.setState({ popped: { chat: { sessionId: 'ses-1' } } as never });
    try {
      renderHeader();
      fireEvent.click(screen.getByRole('button', { name: /waiting for your answer/i }));
      expect(h.openPanel).toHaveBeenCalledWith('ses-1', 'chat', 'run-2', undefined, 'msg-q');
      expect(useUI.getState().questionFocus).toBeNull();
    } finally {
      useWorkspace.setState({ popped: {} });
    }
  });

  it('keeps the viewed run status and adds the waiting status when the live run is another run', () => {
    h.state.runs = h.make(true);
    useUI.setState({ activeRunId: 'run-1' });
    renderHeader();
    expect(screen.getByText('completed')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /waiting for your answer/i })).toBeInTheDocument();
  });

  it('leaves only the dot of the viewed run on a phone while another run is waiting', () => {
    h.state.runs = h.make(true);
    useUI.setState({ activeRunId: 'run-1' });
    const { unmount } = renderHeader();
    expect(screen.getByText('completed')).toHaveClass('phone:sr-only');
    unmount();
    h.state.runs = h.make(false);
    renderHeader();
    expect(screen.getByText('completed')).not.toHaveClass('phone:sr-only');
  });

  it('shows Waiting for approval, updates the tab title, and focuses the approval in Chat', () => {
    h.state.runs = h.make('approval');
    const reveal = vi.spyOn(useWorkspace.getState(), 'revealPanel');
    useWorkspace.setState({ revealPanel: reveal });
    const { unmount } = renderHeader();
    expect(screen.queryByText('Exploitation')).toBeNull();
    const pill = screen.getByRole('button', { name: /waiting for your approval/i });
    expect(pill).toHaveTextContent('Waiting for approval');
    expect(pill).toHaveClass('pill', 'waiting');
    expect(document.title).toBe('Waiting for approval - REDCELL');
    fireEvent.click(pill);
    expect(reveal).toHaveBeenCalledWith('chat');
    expect(useUI.getState().approvalFocus).toMatchObject({ eventId: 'ie-1' });
    unmount();
    expect(document.title).toBe('REDCELL');
  });

  it('shows the session name in the tab title and reverts after waiting clears', () => {
    h.state.runs = h.make(false);
    const { rerender, unmount } = renderHeader();
    expect(document.title).toBe('Acme - REDCELL');

    h.state.runs = h.make('approval');
    rerender(
      <MemoryRouter initialEntries={['/sessions/ses-1?run=run-2']}>
        <ConsoleHeader sessionId="ses-1" />
        <Routes>
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(document.title).toBe('Waiting for approval - REDCELL');

    h.state.runs = h.make(false);
    rerender(
      <MemoryRouter initialEntries={['/sessions/ses-1?run=run-2']}>
        <ConsoleHeader sessionId="ses-1" />
        <Routes>
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(document.title).toBe('Acme - REDCELL');

    unmount();
    expect(document.title).toBe('REDCELL');
  });

  it('opens the approval in a popped-out Chat window', () => {
    h.state.runs = h.make('approval');
    useWorkspace.setState({ popped: { chat: { sessionId: 'ses-1' } } as never });
    try {
      renderHeader();
      fireEvent.click(screen.getByRole('button', { name: /waiting for your approval/i }));
      expect(h.openPanel).toHaveBeenCalledWith('ses-1', 'chat', 'run-2', undefined, null, 'ie-1');
    } finally {
      useWorkspace.setState({ popped: {} });
    }
  });
});
