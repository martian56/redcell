import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render as baseRender, screen, waitFor, within } from '@testing-library/react';
import type { ReactElement } from 'react';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import type { Shell } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeSessionId: 'ses-1' as string | null };
  const state = { shells: [] as Shell[], fetching: false };
  return {
    ui,
    state,
    close: vi.fn(async () => undefined),
    open: vi.fn(),
    readTerminalText: vi.fn(async () => 'line 1\nline 2'),
  };
});

vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));
vi.mock('@/features/hooks', () => ({
  useShellList: () => ({ data: h.state.shells, isLoading: false, isFetching: h.state.fetching }),
  useOpenShell: () => ({ mutateAsync: h.open, isPending: false }),
  useCloseShell: () => ({ mutateAsync: h.close }),
}));
vi.mock('@/lib/terminals', () => ({
  disposeTerminal: vi.fn(),
  reapTerminals: vi.fn(),
  readTerminalText: h.readTerminalText,
}));
vi.mock('./Terminal', () => ({
  Terminal: ({ shellId, closed }: { shellId: string; closed?: boolean }) => (
    <div data-testid="terminal" data-shell={shellId} data-closed={String(!!closed)} />
  ),
}));

import { useShells } from '@/store/shells';
import { TerminalsPanel } from './TerminalsPanel';

const CLOSED_LINE = 'This shell is closed and no longer takes input.';

function shell(id: string, over: Partial<Shell>): Shell {
  return { id, sessionId: 'ses-1', kind: 'reverse', label: id, status: 'running', pty: true, buffer: '', ...over };
}

beforeEach(() => {
  h.close.mockClear();
  h.ui.activeSessionId = 'ses-1';
  useShells.setState({ active: {} });
  h.state.shells = [];
  h.state.fetching = false;
});

let search = '';

function Location() {
  search = useLocation().search;
  return null;
}

function render(ui: ReactElement, url = '/') {
  return baseRender(ui, {
    wrapper: ({ children }) => (
      <MemoryRouter initialEntries={[url]}>
        {children}
        <Location />
      </MemoryRouter>
    ),
  });
}

describe('TerminalsPanel', () => {
  it('lists running shells first and opens the first running one', () => {
    h.state.shells = [
      shell('rev-old', { status: 'closed' }),
      shell('op-1', { kind: 'interactive', status: 'running' }),
    ];
    const { rerender } = render(<TerminalsPanel />);
    rerender(<TerminalsPanel />);

    const tabs = screen.getAllByRole('button').filter((b) => b.textContent?.startsWith('rev-old') || b.textContent?.startsWith('op-1'));
    expect(tabs.map((t) => t.textContent)).toEqual(['op-1', 'rev-oldclosed']);
    expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'op-1');
    expect(screen.getByTestId('terminal')).toHaveAttribute('data-closed', 'false');
    expect(screen.queryByText(CLOSED_LINE)).not.toBeInTheDocument();
  });

  it('shows a closed reverse shell as closed when it is the only one', () => {
    h.state.shells = [shell('rev-old', { status: 'closed', buffer: 'uid=0(root)\r\n' })];
    const { rerender } = render(<TerminalsPanel />);
    rerender(<TerminalsPanel />);

    expect(screen.getByText('closed')).toBeInTheDocument();
    expect(screen.getByText(CLOSED_LINE)).toBeInTheDocument();
    expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'rev-old');
    expect(screen.getByTestId('terminal')).toHaveAttribute('data-closed', 'true');
  });

  it('switches an open shell to closed when its status changes', () => {
    h.state.shells = [shell('rev-1', { status: 'running' })];
    const { rerender } = render(<TerminalsPanel />);
    rerender(<TerminalsPanel />);
    const before = screen.getByTestId('terminal');
    expect(before).toHaveAttribute('data-closed', 'false');

    h.state.shells = [shell('rev-1', { status: 'closed' })];
    rerender(<TerminalsPanel />);

    expect(screen.getByTestId('terminal')).toBe(before);
    expect(screen.getByTestId('terminal')).toHaveAttribute('data-closed', 'true');
    expect(screen.getByText(CLOSED_LINE)).toBeInTheDocument();
  });

  it('leaves idle tool shells as they are', () => {
    h.state.shells = [shell('tool-1', { kind: 'tool', status: 'idle' })];
    render(<TerminalsPanel />);

    expect(screen.queryByText('closed')).not.toBeInTheDocument();
    expect(screen.queryByText(CLOSED_LINE)).not.toBeInTheDocument();
    expect(screen.getByTestId('terminal')).toHaveAttribute('data-closed', 'false');
  });
});

it('gives each terminal its own labelled close button', () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  render(<TerminalsPanel />);
  const close = screen.getByRole('button', { name: 'Close sh-2' });
  expect(close).not.toHaveAttribute('tabindex', '-1');
  expect(close.parentElement!.closest('button')).toBeNull();
  fireEvent.click(close);
  fireEvent.click(screen.getByRole('button', { name: 'Close terminal' }));
  expect(h.close).toHaveBeenCalledWith('sh-2');
});

it.each(['running', 'idle'] as const)('asks before closing a shell that is %s', (status) => {
  h.state.shells = [shell('rev-1', { status })];
  render(<TerminalsPanel />);
  const close = screen.getByRole('button', { name: 'Close rev-1' });

  fireEvent.click(close);
  const dialog = screen.getByRole('dialog', { name: 'Close terminal' });
  expect(dialog).toHaveTextContent(
    'Close "rev-1"? It is removed from this session and its output is deleted. This cannot be undone.',
  );
  expect(h.close).not.toHaveBeenCalled();

  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(h.close).not.toHaveBeenCalled();

  fireEvent.click(close);
  fireEvent.click(screen.getByRole('button', { name: 'Close terminal' }));
  expect(h.close).toHaveBeenCalledTimes(1);
  expect(h.close).toHaveBeenCalledWith('rev-1');
});

it('closes a shell that has already ended without a question', () => {
  h.state.shells = [shell('rev-old', { status: 'closed' })];
  render(<TerminalsPanel />);
  fireEvent.click(screen.getByRole('button', { name: 'Close rev-old' }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(h.close).toHaveBeenCalledWith('rev-old');
});

it('keeps the picked terminal in the URL and restores it from there', () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  const first = render(<TerminalsPanel />);
  fireEvent.click(screen.getByRole('button', { name: 'sh-2' }));
  expect(search).toBe('?terminal=sh-2');
  first.unmount();

  useShells.setState({ active: {} });
  render(<TerminalsPanel />, `/${search}`);
  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-2');
});

it('keeps the picked terminal of a session when you come back to it', () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  const first = render(<TerminalsPanel />);
  fireEvent.click(screen.getByRole('button', { name: 'sh-2' }));
  first.unmount();

  render(<TerminalsPanel />);
  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-2');
});

it('falls back to the default terminal when the URL names one that is gone', () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  useShells.setState({ active: { 'ses-1': 'sh-2' } });
  render(<TerminalsPanel />, '/?terminal=gone');
  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-1');
  expect(useShells.getState().active['ses-1']).toBe('sh-2');
});

it('puts the terminal of a session back in the URL when you come back to it', () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  useShells.setState({ active: { 'ses-1': 'sh-2' } });
  render(<Routes><Route path="/sessions/:id" element={<TerminalsPanel />} /></Routes>, '/sessions/ses-1');
  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-2');
  expect(search).toBe('?terminal=sh-2');
});

it('does not write the terminal of the previous session into the URL of the next one', () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  useShells.setState({ active: { 'ses-1': 'sh-2' } });
  render(<Routes><Route path="/sessions/:id" element={<TerminalsPanel />} /></Routes>, '/sessions/ses-2');
  expect(search).toBe('');
});

it('moves to a running terminal after you close the selected one', async () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  const view = render(<TerminalsPanel />);
  fireEvent.click(screen.getByRole('button', { name: 'sh-2' }));
  h.close.mockImplementationOnce(async () => {
    h.state.shells = [shell('sh-1', {}), shell('sh-2', { status: 'closed' })];
    return undefined;
  });
  fireEvent.click(screen.getByRole('button', { name: 'Close sh-2' }));
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Close terminal' })));
  view.rerender(<TerminalsPanel />);

  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-1');
  expect(screen.getByRole('button', { name: 'sh-1' })).toHaveAttribute('aria-pressed', 'true');
  expect(useShells.getState().active['ses-1']).toBe('sh-1');
  expect(search).toBe('');
});

it('keeps the terminal picked while another one is closing', async () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {}), shell('sh-3', {})];
  const view = render(<TerminalsPanel />);
  fireEvent.click(screen.getByRole('button', { name: 'sh-2' }));
  let closed: () => void = () => undefined;
  h.close.mockImplementationOnce(() => new Promise<undefined>((resolve) => { closed = () => resolve(undefined); }));
  fireEvent.click(screen.getByRole('button', { name: 'Close sh-2' }));
  fireEvent.click(screen.getByRole('button', { name: 'Close terminal' }));
  fireEvent.click(screen.getByRole('button', { name: 'sh-3' }));
  h.state.shells = [shell('sh-1', {}), shell('sh-2', { status: 'closed' }), shell('sh-3', {})];
  await act(async () => closed());
  view.rerender(<TerminalsPanel />);

  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-3');
  expect(useShells.getState().active['ses-1']).toBe('sh-3');
  expect(search).toBe('?terminal=sh-3');
});

it('leaves a terminal that was picked while it was closing', async () => {
  h.state.shells = [shell('sh-1', {}), shell('sh-2', {})];
  const view = render(<TerminalsPanel />);
  let closed: () => void = () => undefined;
  h.close.mockImplementationOnce(() => new Promise<undefined>((resolve) => { closed = () => resolve(undefined); }));
  fireEvent.click(screen.getByRole('button', { name: 'Close sh-2' }));
  fireEvent.click(screen.getByRole('button', { name: 'Close terminal' }));
  fireEvent.click(screen.getByRole('button', { name: 'sh-2' }));
  h.state.shells = [shell('sh-1', {}), shell('sh-2', { status: 'closed' })];
  await act(async () => closed());
  view.rerender(<TerminalsPanel />);

  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-1');
  expect(search).toBe('');
});

it('waits for the terminal list before it replaces a remembered terminal', () => {
  h.state.shells = [shell('sh-1', {})];
  h.state.fetching = true;
  useShells.setState({ active: { 'ses-1': 'sh-new' } });
  const view = render(<TerminalsPanel />);
  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-1');
  expect(useShells.getState().active['ses-1']).toBe('sh-new');

  h.state.shells = [shell('sh-1', {}), shell('sh-new', {})];
  h.state.fetching = false;
  view.rerender(<TerminalsPanel />);
  expect(screen.getByTestId('terminal')).toHaveAttribute('data-shell', 'sh-new');
});

it('replaces a remembered terminal that is missing from the settled list', () => {
  h.state.shells = [shell('sh-1', {})];
  useShells.setState({ active: { 'ses-1': 'gone' } });
  render(<TerminalsPanel />);
  expect(useShells.getState().active['ses-1']).toBe('sh-1');
});

it('does not change the URL when a new terminal opens after you left the panel', async () => {
  h.state.shells = [shell('sh-1', {})];
  let opened: (s: Shell) => void = () => undefined;
  h.open.mockReturnValueOnce(new Promise<Shell>((resolve) => { opened = resolve; }));
  function Page() {
    const location = useLocation();
    const navigate = useNavigate();
    return (
      <>
        <span data-testid="path">{location.pathname}</span>
        <button type="button" onClick={() => navigate('/elsewhere')}>leave</button>
        {location.pathname === '/' ? <TerminalsPanel /> : null}
      </>
    );
  }
  render(<Page />);
  fireEvent.click(screen.getByRole('button', { name: 'New' }));
  fireEvent.click(screen.getByRole('button', { name: 'leave' }));
  await act(async () => opened(shell('sh-new', {})));

  expect(screen.getByTestId('path')).toHaveTextContent('/elsewhere');
});

it('hides Save output when no shell is open and downloads sanitized label.txt when open', async () => {
  const { rerender } = render(<TerminalsPanel />);
  expect(screen.queryByRole('button', { name: 'Save output' })).not.toBeInTheDocument();

  h.state.shells = [shell('rev-1', { label: 'root@target: /tmp', status: 'closed' })];
  rerender(<TerminalsPanel />);

  const saveBtn = screen.getByRole('button', { name: 'Save output' });
  expect(saveBtn).toHaveAttribute('data-tip', 'Save output');
  expect(saveBtn).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

  const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:term');
  const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  let downloadedName = '';
  const origAppend = document.body.appendChild.bind(document.body);
  const appendSpy = vi.spyOn(document.body, 'appendChild').mockImplementation((node) => {
    if (node instanceof HTMLAnchorElement) downloadedName = node.download;
    return origAppend(node);
  });

  try {
    fireEvent.click(saveBtn);
    expect(h.readTerminalText).toHaveBeenCalledWith('rev-1');
    await waitFor(() => expect(createUrl).toHaveBeenCalledTimes(1));
    expect(downloadedName).toBe('root_target_tmp.txt');
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(revokeUrl).toHaveBeenCalledWith('blob:term');
  } finally {
    createUrl.mockRestore();
    revokeUrl.mockRestore();
    clickSpy.mockRestore();
    appendSpy.mockRestore();
  }
});
