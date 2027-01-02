import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { arrangeTiles } from '@/test/arrangeTiles';
import { useWorkspace, usedPanels } from '@/store/workspace';
import { useUI } from '@/store/ui';
import { useToasts } from '@/components/ui/toast';
import { forgetPanelWindows } from '@/lib/popout';

vi.mock('./panels/PanelView', () => ({
  PanelView: ({ id }: { id: string }) => <textarea data-testid={`panel-${id}`} aria-label={id} />,
}));

const run = { id: 'run-1', status: 'running', phase: 'Recon', model: 'm', tokens: 10, costUsd: 0.5 };
const idle = { mutate: vi.fn(), isPending: false };

const sessionData = vi.hoisted(() => ({ current: undefined as unknown, pendingApprovals: 0 }));

vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: sessionData.current }),
  usePendingApprovalCount: () => sessionData.pendingApprovals,
  useRun: () => ({ data: run }),
  useRuns: () => ({ data: undefined }),
  useElapsed: () => 0,
  useModelFacts: () => undefined,
  useRunControls: () => ({ pause: idle, resume: idle, stop: idle, stopping: [] }),
  useCoverageStats: () => ({ data: undefined }),
  useEngagementMemories: () => ({ data: undefined }),
  useStartSession: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));

vi.mock('./RunSwitcher', () => ({ RunSwitcher: () => null, runStatusWord: (s: string) => s }));
vi.mock('./NewRunDialog', () => ({ NewRunDialog: () => null }));

import { useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { Dialog } from '@/components/ui/Dialog';
import { ConsoleHeader } from './ConsoleHeader';
import { Workspace } from './Workspace';

function chatTile(): string {
  const entry = Object.entries(useWorkspace.getState().tiles).find(([, t]) => t.panels.includes('chat'));
  return entry![0];
}

function buttonFor(tileId: string, name: string): HTMLElement {
  const panel = screen.getByTestId(`panel-${useWorkspace.getState().tiles[tileId]!.active}`);
  const win = panel.closest('.mosaic-window') as HTMLElement;
  return Array.from(win.querySelectorAll<HTMLElement>('button')).find((b) => b.getAttribute('aria-label') === name)!;
}

beforeEach(() => {
  sessionData.pendingApprovals = 0;
  useWorkspace.setState({ popped: {} });
  useWorkspace.getState().applyKind('network');
  useWorkspace.getState().reset();
  arrangeTiles();
});

describe('Workspace maximize', () => {
  it('renders a maximize button before the add button in every group', () => {
    render(<Workspace />);
    const buttons = screen.getAllByRole('button', { name: 'Maximize panel' });
    expect(buttons.length).toBe(Object.keys(useWorkspace.getState().tiles).length);
    const first = buttons[0]!;
    expect(first).toHaveAttribute('aria-pressed', 'false');
    expect(first).toHaveAttribute('data-tip', 'Maximize panel');
    const next = first.nextElementSibling as HTMLElement;
    expect(next.querySelector('[data-tip="Add a tab to this panel"]')).not.toBeNull();
  });

  it('maximizes a group, keeps the others mounted and restores with the same button', () => {
    render(<Workspace />);
    const id = chatTile();
    fireEvent.click(buttonFor(id, 'Maximize panel'));
    expect(useWorkspace.getState().maximized).toBe(id);
    const restore = buttonFor(id, 'Restore panel');
    expect(restore).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('panel-chat').closest('.mosaic-window')).toHaveClass('tile-max');
    expect(document.querySelector('.mosaic')).toHaveClass('is-maxed');
    expect(screen.getByTestId('panel-agents')).toBeInTheDocument();
    fireEvent.click(restore);
    expect(useWorkspace.getState().maximized).toBeNull();
    expect(document.querySelector('.mosaic')).not.toHaveClass('is-maxed');
  });

  it('keeps a hidden group draft while another group is maximized', () => {
    render(<Workspace />);
    const agents = screen.getByTestId('panel-agents') as HTMLTextAreaElement;
    fireEvent.change(agents, { target: { value: 'draft' } });
    fireEvent.click(buttonFor(chatTile(), 'Maximize panel'));
    useWorkspace.getState().restore();
    expect(screen.getByTestId('panel-agents')).toBe(agents);
    expect(agents.value).toBe('draft');
  });

  it('restores on Escape but not while typing', () => {
    render(<Workspace />);
    const id = chatTile();
    fireEvent.click(buttonFor(id, 'Maximize panel'));
    fireEvent.keyDown(screen.getByTestId('panel-chat'), { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBe(id);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBeNull();
  });

  it('restores on Escape while a section on the page is expanded', () => {
    render(
      <>
        <button type="button" aria-expanded="true">
          Done
        </button>
        <Workspace />
      </>,
    );
    fireEvent.click(buttonFor(chatTile(), 'Maximize panel'));
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBeNull();
  });

  it('toggles on double click of the empty tab strip only', () => {
    render(<Workspace />);
    const id = chatTile();
    const win = screen.getByTestId('panel-chat').closest('.mosaic-window') as HTMLElement;
    const strip = win.querySelector('.ptabs') as HTMLElement;
    fireEvent.doubleClick(strip.querySelector('.ptab-label')!);
    expect(useWorkspace.getState().maximized).toBeNull();
    fireEvent.doubleClick(strip);
    expect(useWorkspace.getState().maximized).toBe(id);
    fireEvent.doubleClick(strip);
    expect(useWorkspace.getState().maximized).toBeNull();
  });

  it('leaves maximize alone when Escape closes the run details popup', () => {
    useWorkspace.setState({ maximized: null });
    render(
      <MemoryRouter>
        <ConsoleHeader sessionId={null} />
        <Workspace />
      </MemoryRouter>,
    );
    const id = chatTile();
    fireEvent.click(buttonFor(id, 'Maximize panel'));
    fireEvent.click(screen.getByRole('button', { name: /^Run details: / }));
    expect(screen.getByRole('dialog', { name: 'Run details' })).toBeVisible();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBe(id);
    expect(screen.queryByRole('dialog', { name: 'Run details' })).toBeNull();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBeNull();
  });

  it('leaves maximize alone when Escape closes the add tab dropdown', () => {
    render(<Workspace />);
    const id = chatTile();
    fireEvent.click(buttonFor(id, 'Maximize panel'));
    const trigger = screen.getByTestId('panel-chat').closest('.mosaic-window')!.querySelector('[aria-haspopup="listbox"]')!;
    fireEvent.click(trigger);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBe(id);
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('leaves maximize alone when Escape closes a modal dialog', () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            New run
          </button>
          <Dialog
            open={open}
            onClose={() => setOpen(false)}
            title="New run"
            footer={
              <button type="button" onClick={() => setOpen(false)}>
                Cancel
              </button>
            }
          >
            body
          </Dialog>
          <Workspace />
        </>
      );
    }
    render(<Harness />);
    const id = chatTile();
    fireEvent.click(buttonFor(id, 'Maximize panel'));
    fireEvent.click(screen.getByRole('button', { name: 'New run' }));
    const dialog = screen.getByRole('dialog', { name: 'New run' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    const cancel = screen.getByRole('button', { name: 'Cancel' });
    cancel.focus();
    fireEvent.keyDown(cancel, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'New run' })).toBeNull();
    expect(useWorkspace.getState().maximized).toBe(id);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(useWorkspace.getState().maximized).toBeNull();
  });
});

function fakeWindow() {
  return { closed: false, focus: vi.fn(), location: { pathname: 'blank', replace: vi.fn() } } as unknown as Window & {
    location: { replace: ReturnType<typeof vi.fn> };
  };
}

describe('Workspace pop out', () => {
  beforeEach(() => {
    forgetPanelWindows();
    useUI.setState({ activeSessionId: 'ses-1', activeRunId: null });
    useToasts.setState({ toasts: [] });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useUI.setState({ activeSessionId: null });
  });

  function tileOf(panel: string): string {
    return Object.entries(useWorkspace.getState().tiles).find(([, t]) => t.panels.includes(panel as never))![0];
  }

  it('renders a pop out button right before maximize in every group', () => {
    render(<Workspace />);
    const buttons = screen.getAllByRole('button', { name: 'Open panel in a new window' });
    expect(buttons.length).toBe(Object.keys(useWorkspace.getState().tiles).length);
    expect(buttons[0]).toHaveAttribute('data-tip', 'Open panel in a new window');
    expect(buttons[0]).toHaveClass('tiletb-btn');
    expect(buttons[0]!.nextElementSibling).toHaveAttribute('aria-label', 'Maximize panel');
  });

  it('opens the active tab in a named window and hides it in this console', () => {
    const w = fakeWindow();
    const open = vi.spyOn(window, 'open').mockReturnValue(w);
    const id = tileOf('loot');
    useWorkspace.getState().setActive(id, 'loot');
    render(<Workspace />);
    fireEvent.click(buttonFor(id, 'Open panel in a new window'));
    expect(open).toHaveBeenCalledWith('', 'redcell-panel-ses-1-loot', expect.stringContaining('popup'));
    expect(w.location.replace).toHaveBeenCalledWith('/sessions/ses-1/panel/loot');
    expect(usedPanels(useWorkspace.getState().tiles).has('loot')).toBe(true);
    expect(useWorkspace.getState().popped.loot).toEqual({ sessionId: 'ses-1' });
    expect(screen.queryByTestId('panel-loot')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Close Loot & creds' })).toBeNull();
  });

  it('always puts the selected run in the window address', () => {
    const w = fakeWindow();
    vi.spyOn(window, 'open').mockReturnValue(w);
    useUI.setState({ activeRunId: 'run-1' });
    sessionData.current = { id: 'ses-1', kind: 'network', activeRunId: 'run-1' };
    render(<Workspace />);
    fireEvent.click(buttonFor(tileOf('chat'), 'Open panel in a new window'));
    sessionData.current = undefined;
    expect(w.location.replace).toHaveBeenCalledWith('/sessions/ses-1/panel/chat?run=run-1');
  });

  it('keeps the layout and shows a notice when the popup is blocked', () => {
    vi.spyOn(window, 'open').mockReturnValue(null);
    render(<Workspace />);
    const id = tileOf('chat');
    const before = useWorkspace.getState().tiles;
    fireEvent.click(buttonFor(id, 'Open panel in a new window'));
    expect(useWorkspace.getState().tiles).toBe(before);
    expect(useToasts.getState().toasts).toHaveLength(1);
  });

  it('lists a popped out panel in the add menu as its window and focuses it', () => {
    const w = fakeWindow();
    const open = vi.spyOn(window, 'open').mockReturnValue(w);
    render(<Workspace />);
    fireEvent.click(buttonFor(tileOf('chat'), 'Open panel in a new window'));
    const add = document.querySelector('[data-tip="Add a tab to this panel"]') as HTMLElement;
    fireEvent.click(add.closest('button')!);
    const listbox = screen.getByRole('listbox');
    expect(listbox).toHaveTextContent('Go to Chat window');
    expect(listbox).not.toHaveTextContent('Add Chat');
    fireEvent.click(screen.getByText('Go to Chat window'));
    expect(open).toHaveBeenCalledTimes(1);
    expect(w.focus).toHaveBeenCalledTimes(2);
  });

  it('has no pop out button on mobile', () => {
    vi.spyOn(window, 'matchMedia').mockImplementation(
      (q: string) =>
        ({ matches: true, media: q, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList,
    );
    render(
      <MemoryRouter>
        <Workspace />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: 'Open panel in a new window' })).toBeNull();
  });

  it('hides a group whose tabs are all in windows and shows it again in place', () => {
    vi.spyOn(window, 'open').mockReturnValue(fakeWindow());
    render(<Workspace />);
    const groups = document.querySelectorAll('.mosaic-window').length;
    fireEvent.click(buttonFor(tileOf('agents'), 'Open panel in a new window'));
    expect(document.querySelectorAll('.mosaic-window').length).toBe(groups - 1);
    expect(screen.queryByTestId('panel-agents')).toBeNull();
    act(() => useWorkspace.getState().dock('agents'));
    expect(document.querySelectorAll('.mosaic-window').length).toBe(groups);
    expect(screen.getByTestId('panel-agents')).toBeInTheDocument();
  });

  it('closing a group keeps the tabs that are in windows', () => {
    vi.spyOn(window, 'open').mockReturnValue(fakeWindow());
    const id = tileOf('loot');
    useWorkspace.getState().setActive(id, 'loot');
    render(<Workspace />);
    fireEvent.click(buttonFor(id, 'Open panel in a new window'));
    const win = screen.getByTestId('panel-surface').closest('.mosaic-window') as HTMLElement;
    fireEvent.click(win.querySelector('[data-tip="Close panel"]')!);
    expect(useWorkspace.getState().tiles[id]!.panels).toEqual(['loot']);
  });

  it('shows a badge on the Interceptions tab when approvals are pending', () => {
    sessionData.current = { id: 'ses-1', kind: 'network', status: 'active' };
    sessionData.pendingApprovals = 2;
    useUI.setState({ activeSessionId: 'ses-1' });
    const { rerender } = render(<Workspace />);
    const badge = screen.getByLabelText('2 pending approvals');
    expect(badge).toHaveTextContent('2');
    expect(badge.closest('.ptab-label')).toHaveTextContent('Interceptions');

    sessionData.pendingApprovals = 0;
    rerender(<Workspace />);
    expect(screen.queryByLabelText(/pending approvals/)).toBeNull();
    sessionData.current = undefined;
  });
});

it('names the add and close buttons of a panel header', () => {
  render(<Workspace />);
  expect(screen.getAllByRole('button', { name: 'Add a tab to this panel' }).length).toBeGreaterThan(0);
  expect(screen.getAllByRole('button', { name: 'Close panel' }).length).toBeGreaterThan(0);
});

it('marks the active panel tab button with aria-pressed', () => {
  const id = chatTile();
  useWorkspace.getState().addTab(id, 'reports');
  useWorkspace.getState().setActive(id, 'chat');
  render(<Workspace />);
  const chatTab = screen.getByRole('button', { name: 'Chat' });
  const reportsTab = screen.getByRole('button', { name: 'Reports' });
  expect(chatTab).toHaveAttribute('aria-pressed', 'true');
  expect(reportsTab).toHaveAttribute('aria-pressed', 'false');

  fireEvent.click(reportsTab);
  expect(chatTab).toHaveAttribute('aria-pressed', 'false');
  expect(reportsTab).toHaveAttribute('aria-pressed', 'true');
});
