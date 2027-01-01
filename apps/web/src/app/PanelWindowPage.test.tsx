import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => ({
  session: { data: undefined as unknown, error: null as unknown, isLoading: false, isError: false, refetch: vi.fn() },
  leave: vi.fn(),
  stop: vi.fn(),
  start: vi.fn(),
}));

vi.mock('@/features/hooks', () => ({ useSession: () => h.session }));
vi.mock('./panels/PanelView', () => ({ PanelView: ({ id }: { id: string }) => <div data-testid={`panel-${id}`} /> }));
vi.mock('@/lib/popout', async (importOriginal) => ({
  openerShowsConsole: (await importOriginal<typeof import('@/lib/popout')>()).openerShowsConsole,
  startPanelAnnouncer: (...args: unknown[]) => {
    h.start(...args);
    return { leave: h.leave, stop: h.stop };
  },
}));

import { PanelWindowPage, panelAllowed } from './PanelWindowPage';

function renderAt(url: string) {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/sessions/:id/panel/:panel" element={<PanelWindowPage />} />
        <Route path="/sessions/:id" element={<div data-testid="console" />} />
      </Routes>
    </MemoryRouter>,
  );
}

const SESSION = { id: 'ses-1', name: 'Acme external', kind: 'network', activeRunId: 'run-9' };

beforeEach(() => {
  h.session = { data: SESSION, error: null, isLoading: false, isError: false, refetch: vi.fn() };
  h.leave.mockReset();
  h.stop.mockReset();
  h.start.mockReset();
  useUI.setState({ activeSessionId: null, activeRunId: null });
  document.title = 'REDCELL';
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('PanelWindowPage', () => {
  it('shows the session, the panel and a way back, with the panel filling the window', () => {
    renderAt('/sessions/ses-1/panel/terminals');
    expect(screen.getByText('Acme external')).toBeInTheDocument();
    expect(screen.getByText('Terminals')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Return to console' })).toBeInTheDocument();
    expect(screen.getByTestId('panel-terminals').parentElement).toHaveClass('pwin-body');
    expect(document.title).toBe('Terminals, Acme external');
  });

  it('sets up the session and its active run like the console does', () => {
    renderAt('/sessions/ses-1/panel/chat');
    expect(useUI.getState().activeSessionId).toBe('ses-1');
    expect(useUI.getState().activeRunId).toBe('run-9');
  });

  it('follows the run given in the address', () => {
    renderAt('/sessions/ses-1/panel/chat?run=run-2');
    expect(useUI.getState().activeRunId).toBe('run-2');
  });

  it('switches to the run the console asks for and keeps it when the session reloads', () => {
    const view = renderAt('/sessions/ses-1/panel/chat?run=run-2');
    const showRun = h.start.mock.calls[0]![3] as (runId: string) => void;
    act(() => showRun('run-9'));
    expect(useUI.getState().activeRunId).toBe('run-9');
    h.session = { data: { ...SESSION }, error: null, isLoading: false, isError: false, refetch: vi.fn() };
    view.rerender(
      <MemoryRouter>
        <Routes>
          <Route path="/sessions/:id/panel/:panel" element={<PanelWindowPage />} />
          <Route path="/sessions/:id" element={<div data-testid="console" />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(useUI.getState().activeRunId).toBe('run-9');
    expect(h.start).toHaveBeenCalledTimes(1);
  });

  it('announces itself for its session and panel and stops on unmount', () => {
    const view = renderAt('/sessions/ses-1/panel/chat');
    expect(h.start).toHaveBeenCalledWith('ses-1', 'chat', undefined, expect.any(Function));
    view.unmount();
    expect(h.stop).toHaveBeenCalled();
    expect(document.title).toBe('REDCELL');
  });

  it('returns by telling the console and closing when it has an opener', () => {
    const opener = { closed: false, focus: vi.fn(), location: { pathname: '/sessions/ses-1' } };
    Object.defineProperty(window, 'opener', { value: opener, configurable: true, writable: true });
    const close = vi.spyOn(window, 'close').mockImplementation(() => undefined);
    renderAt('/sessions/ses-1/panel/chat');
    fireEvent.click(screen.getByRole('button', { name: 'Return to console' }));
    expect(h.leave).toHaveBeenCalled();
    expect(opener.focus).toHaveBeenCalled();
    expect(close).toHaveBeenCalled();
    Object.defineProperty(window, 'opener', { value: null, configurable: true, writable: true });
  });

  it('does not close into an opener that left the session console', () => {
    const opener = { closed: false, focus: vi.fn(), location: { pathname: '/overview' } };
    Object.defineProperty(window, 'opener', { value: opener, configurable: true, writable: true });
    const close = vi.spyOn(window, 'close').mockImplementation(() => undefined);
    renderAt('/sessions/ses-1/panel/chat');
    fireEvent.click(screen.getByRole('button', { name: 'Return to console' }));
    expect(h.leave).toHaveBeenCalled();
    expect(opener.focus).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
    Object.defineProperty(window, 'opener', { value: null, configurable: true, writable: true });
  });

  it('sends an unknown panel back to the console', () => {
    renderAt('/sessions/ses-1/panel/nope');
    expect(screen.getByTestId('console')).toBeInTheDocument();
  });

  it('says so when the panel is not part of the session and never announces it', () => {
    renderAt('/sessions/ses-1/panel/device');
    expect(screen.getByText('Device is not part of this session.')).toBeInTheDocument();
    expect(screen.queryByTestId('panel-device')).toBeNull();
    expect(h.start).not.toHaveBeenCalled();
    vi.spyOn(window, 'close').mockImplementation(() => undefined);
    fireEvent.click(screen.getByRole('button', { name: 'Return to console' }));
    expect(h.leave).not.toHaveBeenCalled();
  });

  it('waits for the session before announcing', () => {
    h.session = { data: undefined, error: null, isLoading: true, isError: false, refetch: vi.fn() };
    const view = renderAt('/sessions/ses-1/panel/chat');
    expect(h.start).not.toHaveBeenCalled();
    h.session = { data: SESSION, error: null, isLoading: false, isError: false, refetch: vi.fn() };
    view.rerender(
      <MemoryRouter initialEntries={['/sessions/ses-1/panel/chat']}>
        <Routes>
          <Route path="/sessions/:id/panel/:panel" element={<PanelWindowPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(h.start).toHaveBeenCalledWith('ses-1', 'chat', undefined, expect.any(Function));
  });

  it('offers a retry when the session cannot be loaded', async () => {
    const refetch = vi.fn().mockResolvedValue(undefined);
    h.session = {
      data: undefined,
      error: Object.assign(new Error('500'), { status: 500 }),
      isLoading: false,
      isError: true,
      refetch,
    };
    renderAt('/sessions/ses-1/panel/chat');
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load the session.');
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    });
    expect(refetch).toHaveBeenCalledTimes(1);
  });

  it('shows not found without retry when the session request returns 404', () => {
    h.session = {
      data: undefined,
      error: Object.assign(new Error('404'), { status: 404 }),
      isLoading: false,
      isError: true,
      refetch: vi.fn(),
    };
    renderAt('/sessions/ses-1/panel/chat');
    expect(screen.getByText('This session was not found.')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
  });

  it('says when the session was not found without showing a retry button', () => {
    h.session = { data: undefined, error: null, isLoading: false, isError: false, refetch: vi.fn() };
    renderAt('/sessions/ses-1/panel/chat');
    expect(screen.getByText('This session was not found.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
  });
});

describe('panelAllowed', () => {
  it('follows the session kind and keeps the device to mobile sessions', () => {
    expect(panelAllowed('terminals', 'network')).toBe(true);
    expect(panelAllowed('device', 'network')).toBe(false);
    expect(panelAllowed('device', 'mobile')).toBe(true);
    expect(panelAllowed('browser', 'code')).toBe(false);
    expect(panelAllowed('plan', 'osint')).toBe(true);
  });
});
