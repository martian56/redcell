import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useWorkspace } from '@/store/workspace';

vi.mock('./panels/PanelView', () => ({
  PanelView: ({ id }: { id: string }) => <textarea data-testid={`panel-${id}`} aria-label={id} />,
}));

const run = { id: 'run-1', status: 'running', phase: 'Recon', model: 'm', tokens: 10, costUsd: 0.5 };
const idle = { mutate: vi.fn(), isPending: false };

vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: undefined }),
  useRun: () => ({ data: run }),
  useElapsed: () => 0,
  useRunControls: () => ({ pause: idle, resume: idle, stop: idle }),
  useCoverageStats: () => ({ data: undefined }),
  useEngagementMemories: () => ({ data: undefined }),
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
  useWorkspace.getState().applyKind('network');
  useWorkspace.getState().reset();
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
    fireEvent.click(screen.getByRole('button', { name: 'Run details' }));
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
