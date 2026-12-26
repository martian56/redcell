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
  const start = vi.fn(async () => ({ ok: true }));
  const control = vi.fn(async () => ({ owner: 'operator' }));
  return {
    start,
    control,
    instances: [] as { state: string; serverClosed: () => void }[],
    disconnects: 0,
    errors: [] as string[],
    autoConnect: true,
    apiObj: { browser: { start, control, vncUrl: (id: string) => `ws://x/api/v1/ws/browser/${id}` } },
  };
});
vi.mock('@/lib/api', () => ({ useApi: () => h.apiObj }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: 'ses-1' }),
}));

import { useToasts } from '@/components/ui/toast';
import { BrowserPanel } from './BrowserPanel';

describe('BrowserPanel', () => {
  beforeEach(() => {
    h.instances.length = 0;
    h.disconnects = 0;
    h.errors.length = 0;
    h.autoConnect = true;
    h.start.mockReset();
    h.start.mockImplementation(async () => ({ ok: true }));
  });

  it('starts the browser on mount and toggles operator control once connected', async () => {
    render(<BrowserPanel />);
    // Auto-connect on mount calls start, then noVNC connects -> Take control shows.
    const takeBtn = await screen.findByRole('button', { name: /take control/i });
    expect(h.start).toHaveBeenCalledWith('ses-1');
    fireEvent.click(takeBtn);
    expect(await screen.findByRole('button', { name: /release control/i })).toBeInTheDocument();
    expect(h.control).toHaveBeenCalledWith('ses-1', 'operator');
  });

  it('says so when control could not be taken', async () => {
    useToasts.setState({ toasts: [] });
    h.control.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    await vi.waitFor(() =>
      expect(useToasts.getState().toasts.map((t) => t.title)).toEqual(['Could not take control of the browser.']),
    );
    expect(screen.getByRole('button', { name: /take control/i })).toBeInTheDocument();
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
});
