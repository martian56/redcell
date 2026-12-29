import { StrictMode, act } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('@novnc/novnc', () => ({
  default: class {
    viewOnly = true;
    scaleViewport = true;
    state = 'connecting';
    listeners: Record<string, (() => void)[]> = {};
    constructor() {
      h.instances.push(this);
    }
    addEventListener(type: string, cb: () => void) {
      (this.listeners[type] ??= []).push(cb);
      if (type === 'connect' && h.autoConnect) {
        this.state = 'connected';
        cb();
      }
    }
    removeEventListener() {}
    serverClosed() {
      this.state = 'disconnected';
      this.listeners.disconnect?.forEach((cb) => cb());
    }
    disconnect() {
      h.disconnects += 1;
      if (this.state === 'disconnected') {
        h.errors.push('Tried changing state of a disconnected RFB object');
        return;
      }
      this.state = 'disconnecting';
    }
  },
}));

// vi.hoisted so the spies exist before vi.mock's factory runs (it is hoisted above imports).
const h = vi.hoisted(() => {
  const start = vi.fn(async (_id: string): Promise<{ ok: boolean; owner?: string }> => ({ ok: true }));
  const control = vi.fn(async (_id: string, owner: string) => ({ owner }));
  return {
    start,
    control,
    sessionId: 'ses-1',
    instances: [] as { state: string; viewOnly: boolean; serverClosed: () => void }[],
    disconnects: 0,
    errors: [] as string[],
    autoConnect: true,
    apiObj: { browser: { start, control, vncUrl: (id: string) => `ws://x/api/v1/ws/browser/${id}` } },
  };
});
vi.mock('@/lib/api', () => ({ useApi: () => h.apiObj }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: h.sessionId }),
}));

import { BrowserPanel } from './BrowserPanel';

describe('BrowserPanel', () => {
  beforeEach(() => {
    h.instances.length = 0;
    h.disconnects = 0;
    h.errors.length = 0;
    h.autoConnect = true;
    h.start.mockReset();
    h.start.mockImplementation(async () => ({ ok: true }));
    h.control.mockClear();
    h.sessionId = 'ses-1';
  });

  const takeControl = async () => {
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    await screen.findByText(/you have control/);
  };

  it('starts the browser on mount and toggles operator control once connected', async () => {
    render(<BrowserPanel />);
    // Auto-connect on mount calls start, then noVNC connects -> Take control shows.
    const takeBtn = await screen.findByRole('button', { name: /take control/i });
    expect(h.start).toHaveBeenCalledWith('ses-1');
    fireEvent.click(takeBtn);
    expect(await screen.findByRole('button', { name: /release control/i })).toBeInTheDocument();
    expect(h.control).toHaveBeenCalledWith('ses-1', 'operator');
  });

  it('does not touch the noVNC client after the server closed it when the panel is left', async () => {
    const { unmount } = render(<BrowserPanel />);
    await screen.findByRole('button', { name: /take control/i });
    act(() => h.instances[0]?.serverClosed());
    expect(await screen.findByText('disconnected')).toBeInTheDocument();
    unmount();
    expect(h.disconnects).toBe(0);
    expect(h.errors).toEqual([]);
  });

  it('disconnects a live client exactly once when the panel is left', async () => {
    const { unmount } = render(<BrowserPanel />);
    await screen.findByRole('button', { name: /take control/i });
    unmount();
    expect(h.disconnects).toBe(1);
    expect(h.instances[0]?.state).toBe('disconnecting');
    expect(h.errors).toEqual([]);
  });

  it('opens no client when the panel is left while the browser is still starting', async () => {
    let finish: (v: { ok: boolean }) => void = () => undefined;
    h.start.mockImplementation(() => new Promise((resolve) => (finish = resolve)));
    const { unmount } = render(<BrowserPanel />);
    unmount();
    await act(async () => finish({ ok: true }));
    expect(h.instances).toHaveLength(0);
  });

  it('keeps a single client when effects run twice in strict mode', async () => {
    h.autoConnect = false;
    render(
      <StrictMode>
        <BrowserPanel />
      </StrictMode>,
    );
    await vi.waitFor(() => expect(h.instances).toHaveLength(1));
    await act(async () => undefined);
    expect(h.instances).toHaveLength(1);
    expect(h.disconnects).toBe(0);
  });

  it('still shows the accepted control owner when the client closed while the request was pending', async () => {
    let accept: (v: { owner: string }) => void = () => undefined;
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    act(() => h.instances[0]?.serverClosed());
    await act(async () => accept({ owner: 'operator' }));
    expect(screen.getByText(/you have control/)).toBeInTheDocument();
    expect(h.errors).toEqual([]);
  });

  it('gives control back to the agent when the panel is closed', async () => {
    const { unmount } = render(<BrowserPanel />);
    await takeControl();
    unmount();
    await vi.waitFor(() => expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent'));
  });

  it('gives control back when the window is closed and reconnects if the page is restored', async () => {
    render(<BrowserPanel />);
    await takeControl();
    act(() => void window.dispatchEvent(new Event('pagehide')));
    expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent');
    await act(async () => void window.dispatchEvent(Object.assign(new Event('pageshow'), { persisted: true })));
    expect(h.start).toHaveBeenCalledTimes(2);
    expect(await screen.findByRole('button', { name: /take control/i })).toBeInTheDocument();
  });

  it('leaves the owner alone when the panel is closed without having taken control', async () => {
    h.start.mockImplementation(async () => ({ ok: true, owner: 'operator' }));
    const { unmount } = render(<BrowserPanel />);
    await screen.findByText(/operator has control/);
    unmount();
    await act(async () => undefined);
    expect(h.control).not.toHaveBeenCalled();
  });

  it('gives control back after a pending take when the panel is closed first', async () => {
    let accept: (v: { owner: string }) => void = () => undefined;
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    const { unmount } = render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    await vi.waitFor(() => expect(h.control).toHaveBeenCalledTimes(1));
    unmount();
    await act(async () => undefined);
    expect(h.control).toHaveBeenCalledTimes(1);
    await act(async () => accept({ owner: 'operator' }));
    expect(h.control.mock.calls).toEqual([
      ['ses-1', 'operator'],
      ['ses-1', 'agent'],
    ]);
  });

  it('releases the previous session and starts the next one view only', async () => {
    const { rerender } = render(<BrowserPanel />);
    await takeControl();
    h.sessionId = 'ses-2';
    rerender(<BrowserPanel />);
    expect(await screen.findByRole('button', { name: /take control/i })).toBeInTheDocument();
    expect(h.control.mock.calls).toEqual([
      ['ses-1', 'operator'],
      ['ses-1', 'agent'],
    ]);
    expect(h.start).toHaveBeenLastCalledWith('ses-2');
    expect(h.instances[1]?.viewOnly).toBe(true);
  });

  it('releases control before it reconnects', async () => {
    render(<BrowserPanel />);
    await takeControl();
    act(() => h.instances[0]?.serverClosed());
    fireEvent.click(await screen.findByRole('button', { name: /^connect$/i }));
    await vi.waitFor(() => expect(h.start).toHaveBeenCalledTimes(2));
    expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent');
    expect(h.control.mock.invocationCallOrder[1]).toBeLessThan(h.start.mock.invocationCallOrder[1] ?? 0);
    expect(await screen.findByRole('button', { name: /take control/i })).toBeInTheDocument();
  });

  it('shows control the server still holds for the operator and can release it', async () => {
    h.start.mockImplementation(async () => ({ ok: false, owner: 'operator' }));
    render(<BrowserPanel />);
    expect(await screen.findByText(/operator has control/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    expect(await screen.findByText(/agent has control/)).toBeInTheDocument();
    expect(h.control.mock.calls).toEqual([['ses-1', 'agent']]);
  });
});
