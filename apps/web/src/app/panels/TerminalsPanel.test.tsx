import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { Shell } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const ui = { activeSessionId: 'ses-1' as string | null };
  const shellsStore = { active: null as string | null, setActive: (id: string | null) => { shellsStore.active = id; } };
  const state = { shells: [] as Shell[] };
  return { ui, shellsStore, state, close: vi.fn(async () => undefined), readTerminalText: vi.fn(async () => 'line 1\nline 2') };
});

vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));
vi.mock('@/store/shells', () => ({
  useShells: (sel: (s: typeof h.shellsStore) => unknown) => sel(h.shellsStore),
}));
vi.mock('@/features/hooks', () => ({
  useShellList: () => ({ data: h.state.shells, isLoading: false }),
  useOpenShell: () => ({ mutateAsync: vi.fn(), isPending: false }),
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

import { TerminalsPanel } from './TerminalsPanel';

const CLOSED_LINE = 'This shell is closed and no longer takes input.';

function shell(id: string, over: Partial<Shell>): Shell {
  return { id, sessionId: 'ses-1', kind: 'reverse', label: id, status: 'running', pty: true, buffer: '', ...over };
}

beforeEach(() => {
  h.close.mockClear();
  h.shellsStore.active = null;
  h.state.shells = [];
});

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
