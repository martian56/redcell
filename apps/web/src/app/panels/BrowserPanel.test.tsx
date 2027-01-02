import { StrictMode, act } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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
  type OwnerEvent = { owner: 'operator' | 'agent'; claim?: string | null; rev?: number };
  const listeners = new Map<string, Set<(event: OwnerEvent) => void>>();
  const emit = (sessionId: string, event: OwnerEvent) => {
    listeners.get(sessionId)?.forEach((cb) => cb(event));
  };
  const start = vi.fn(async (_id: string): Promise<{ ok: boolean; owner?: string }> => ({ ok: true }));
  const defaultControl = async (
    id: string,
    owner: string,
    options?: { claim?: string; ifHeld?: boolean },
  ): Promise<{ owner: string; claim?: string | null; rev?: number }> => {
    if (owner === 'operator' || owner === 'agent') {
      emit(id, { owner, claim: owner === 'operator' ? (options?.claim ?? null) : null });
    }
    return { owner };
  };
  const control = vi.fn(defaultControl);
  const subscribe = vi.fn((sessionId: string, cb: (event: OwnerEvent) => void) => {
    const subs = listeners.get(sessionId) ?? new Set();
    subs.add(cb);
    listeners.set(sessionId, subs);
    return () => {
      subs.delete(cb);
      if (subs.size === 0) listeners.delete(sessionId);
    };
  });
  return {
    start,
    control,
    defaultControl,
    subscribe,
    listeners,
    emit,
    sessionId: 'ses-1',
    instances: [] as { state: string; viewOnly: boolean; serverClosed: () => void }[],
    disconnects: 0,
    errors: [] as string[],
    autoConnect: true,
    apiObj: { browser: { start, control, subscribe, vncUrl: (id: string) => `ws://x/api/v1/ws/browser/${id}` } },
  };
});
vi.mock('@/lib/api', () => ({ useApi: () => h.apiObj }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: h.sessionId }),
}));

import { runBeforeSignOut } from '@/lib/beforeSignOut';
import { BrowserPanel } from './BrowserPanel';

describe('BrowserPanel', () => {
  beforeEach(() => {
    h.instances.length = 0;
    h.disconnects = 0;
    h.errors.length = 0;
    h.autoConnect = true;
    h.listeners.clear();
    h.start.mockReset();
    h.start.mockImplementation(async () => ({ ok: true }));
    h.control.mockReset();
    h.control.mockImplementation(h.defaultControl);
    h.subscribe.mockClear();
    h.sessionId = 'ses-1';
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  const takenClaim = () => h.control.mock.calls[0]?.[2]?.claim;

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
    expect(h.control).toHaveBeenCalledWith('ses-1', 'operator', { claim: expect.stringMatching(/^[0-9a-f]{32}$/) });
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
    await vi.waitFor(() => expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent', { claim: takenClaim(), ifHeld: true }));
  });

  it('gives control back when the window is closed and reconnects if the page is restored', async () => {
    render(<BrowserPanel />);
    await takeControl();
    act(() => void window.dispatchEvent(new Event('pagehide')));
    expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent', { claim: takenClaim(), ifHeld: true });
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

  it.each(['closed', 'hidden'])('gives control back without waiting for a pending take when the page is %s', async (how) => {
    h.control.mockImplementationOnce(() => new Promise(() => undefined));
    const { unmount } = render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    if (how === 'closed') unmount();
    else act(() => void window.dispatchEvent(new Event('pagehide')));
    expect(h.control.mock.calls).toEqual([
      ['ses-1', 'operator', { claim: takenClaim() }],
      ['ses-1', 'agent', { claim: takenClaim(), ifHeld: true }],
    ]);
  });

  it('opens the next session while the release of the previous one is stalled', async () => {
    const { rerender } = render(<BrowserPanel />);
    await takeControl();
    h.control.mockImplementationOnce(() => new Promise(() => undefined));
    h.sessionId = 'ses-2';
    rerender(<BrowserPanel />);
    expect(await screen.findByRole('button', { name: /take control/i })).toBeInTheDocument();
    expect(h.start).toHaveBeenLastCalledWith('ses-2');
  });

  it('retries a failed release after the panel is closed and stops once it is stored', async () => {
    const { unmount } = render(<BrowserPanel />);
    await takeControl();
    vi.useFakeTimers();
    try {
      h.control.mockRejectedValueOnce(new Error('503')).mockRejectedValueOnce(new Error('503'));
      unmount();
      await vi.advanceTimersByTimeAsync(60_000);
      expect(h.control).toHaveBeenCalledTimes(4);
      expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent', { claim: takenClaim(), ifHeld: true });
    } finally {
      vi.useRealTimers();
    }
  });

  it('gives up on a release that keeps failing', async () => {
    const { unmount } = render(<BrowserPanel />);
    await takeControl();
    vi.useFakeTimers();
    try {
      for (let i = 0; i < 4; i += 1) h.control.mockRejectedValueOnce(new Error('503'));
      unmount();
      await vi.advanceTimersByTimeAsync(60_000);
      expect(h.control).toHaveBeenCalledTimes(5);
    } finally {
      vi.useRealTimers();
    }
  });

  it('sends a release clicked while a take is pending and ignores the late take', async () => {
    let accept: (v: { owner: string }) => void = () => undefined;
    h.start.mockImplementation(async () => ({ ok: true, owner: 'operator' }));
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent', { claim: takenClaim() });
    expect(await screen.findByText(/agent has control/)).toBeInTheDocument();
    await act(async () => accept({ owner: 'operator' }));
    expect(screen.getByText(/agent has control/)).toBeInTheDocument();
    expect(h.instances[0]?.viewOnly).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /take control/i }));
    await screen.findByText(/you have control/);
    expect(h.control.mock.calls[2]?.[2]?.claim).not.toBe(takenClaim());
  });

  it('releases the previous session and starts the next one view only', async () => {
    const { rerender } = render(<BrowserPanel />);
    await takeControl();
    h.sessionId = 'ses-2';
    rerender(<BrowserPanel />);
    expect(await screen.findByRole('button', { name: /take control/i })).toBeInTheDocument();
    expect(h.control.mock.calls).toEqual([
      ['ses-1', 'operator', { claim: takenClaim() }],
      ['ses-1', 'agent', { claim: takenClaim(), ifHeld: true }],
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
    expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent', { claim: takenClaim(), ifHeld: true });
    expect(h.control.mock.invocationCallOrder[1]).toBeLessThan(h.start.mock.invocationCallOrder[1] ?? 0);
    expect(await screen.findByRole('button', { name: /take control/i })).toBeInTheDocument();
  });

  it('shows control the server still holds for the operator and can release it', async () => {
    h.start.mockImplementation(async () => ({ ok: false, owner: 'operator' }));
    render(<BrowserPanel />);
    expect(await screen.findByText(/operator has control/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    expect(await screen.findByText(/agent has control/)).toBeInTheDocument();
    expect(h.control.mock.calls).toEqual([['ses-1', 'agent', undefined]]);
  });

  it('shows the new owner once a failed release is stored after a reconnect', async () => {
    render(<BrowserPanel />);
    await takeControl();
    h.start.mockImplementation(async () => ({ ok: true, owner: 'operator' }));
    h.control.mockRejectedValueOnce(new Error('503'));
    act(() => h.instances[0]?.serverClosed());
    fireEvent.click(await screen.findByRole('button', { name: /^connect$/i }));
    expect(await screen.findByText(/operator has control/)).toBeInTheDocument();
    expect(await screen.findByText(/agent has control/, undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(h.control).toHaveBeenCalledTimes(3);
  });

  it('sends one release however often it is clicked and holds the next take until it is stored', async () => {
    let accept: (v: { owner: string }) => void = () => undefined;
    h.start.mockImplementation(async () => ({ ok: true, owner: 'operator' }));
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    render(<BrowserPanel />);
    await screen.findByRole('button', { name: /take control/i });
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    fireEvent.click(screen.getByRole('button', { name: /take control/i }));
    expect(h.control).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: /release control/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /take control/i })).toBeDisabled();
    await act(async () => accept({ owner: 'agent' }));
    expect(screen.getByText(/agent has control/)).toBeInTheDocument();
    await takeControl();
    expect(h.control).toHaveBeenCalledTimes(2);
  });

  it('says when a release failed and lets it be sent again', async () => {
    render(<BrowserPanel />);
    await takeControl();
    h.control.mockRejectedValueOnce(new Error('503'));
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    expect(await screen.findByText(/you have control · could not change control, try again/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));
    expect(await screen.findByText(/agent has control/)).toBeInTheDocument();
    expect(screen.queryByText(/could not change control/)).toBeNull();
    expect(h.instances[0]?.viewOnly).toBe(true);
  });

  it('gives control back before the operator is signed out', async () => {
    render(<BrowserPanel />);
    await takeControl();
    await act(async () => runBeforeSignOut());
    expect(h.control).toHaveBeenLastCalledWith('ses-1', 'agent', { claim: takenClaim(), ifHeld: true });
  });

  it('updates the label, buttons and input state when another window takes and releases control', async () => {
    const { unmount } = render(<BrowserPanel />);
    await takeControl();
    expect(h.instances[0]?.viewOnly).toBe(false);

    act(() => h.emit('ses-1', { owner: 'operator', claim: 'other-window' }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(screen.queryByText(/you have control/)).toBeNull();
    expect(h.instances[0]?.viewOnly).toBe(true);
    expect(screen.getByRole('button', { name: /take control/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /release control/i })).toBeInTheDocument();

    act(() => h.emit('ses-1', { owner: 'agent', claim: null }));
    expect(screen.getByText(/agent has control/)).toBeInTheDocument();
    expect(h.instances[0]?.viewOnly).toBe(true);
    expect(screen.getByRole('button', { name: /take control/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /release control/i })).toBeNull();

    unmount();
    expect(h.control).toHaveBeenCalledTimes(1);
  });

  it('drops control and locks input when the agent or another window releases it directly', async () => {
    render(<BrowserPanel />);
    await takeControl();
    const firstClaim = takenClaim();
    expect(h.instances[0]?.viewOnly).toBe(false);

    act(() => h.emit('ses-1', { owner: 'agent', claim: null }));
    expect(screen.getByText(/agent has control/)).toBeInTheDocument();
    expect(h.instances[0]?.viewOnly).toBe(true);
    expect(screen.queryByRole('button', { name: /release control/i })).toBeNull();

    await takeControl();
    expect(h.instances[0]?.viewOnly).toBe(false);
    expect(h.control.mock.calls[1]?.[2]?.claim).not.toBe(firstClaim);
  });

  it('does not let a late release retry overwrite a newer owner', async () => {
    render(<BrowserPanel />);
    await takeControl();
    vi.useFakeTimers();
    try {
      let finishRetry: (v: { owner: string }) => void = () => undefined;
      h.start.mockImplementation(async () => ({ ok: true, owner: 'operator' }));
      h.control
        .mockRejectedValueOnce(new Error('503'))
        .mockImplementationOnce(() => new Promise((resolve) => (finishRetry = resolve)));

      act(() => h.instances[0]?.serverClosed());
      fireEvent.click(screen.getByRole('button', { name: /^connect$/i }));
      await act(async () => undefined);
      expect(screen.getByText(/operator has control/)).toBeInTheDocument();

      await vi.advanceTimersByTimeAsync(1000);
      await act(async () => finishRetry({ owner: 'agent' }));
      expect(screen.getByText(/operator has control/)).toBeInTheDocument();
      expect(screen.queryByText(/agent has control/)).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not keep retrying a failed release after sign-out or a 401', async () => {
    const first = render(<BrowserPanel />);
    await takeControl();
    vi.useFakeTimers();
    try {
      h.control.mockRejectedValueOnce(new Error('503'));
      await act(async () => runBeforeSignOut());
      await vi.advanceTimersByTimeAsync(60_000);
      expect(h.control).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
      first.unmount();
    }

    h.control.mockClear();
    const second = render(<BrowserPanel />);
    await takeControl();
    vi.useFakeTimers();
    try {
      h.control.mockRejectedValueOnce(Object.assign(new Error('401'), { status: 401 }));
      second.unmount();
      await vi.advanceTimersByTimeAsync(60_000);
      expect(h.control).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('ignores a late take response after another window already took over on the live stream', async () => {
    let accept: (v: { owner: string }) => void = () => undefined;
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));
    const claim = takenClaim();

    act(() => {
      h.emit('ses-1', { owner: 'operator', claim });
      h.emit('ses-1', { owner: 'operator', claim: 'other-window' });
    });
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(h.instances[0]?.viewOnly).toBe(true);

    await act(async () => accept({ owner: 'operator' }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(screen.queryByText(/you have control/)).toBeNull();
    expect(h.instances[0]?.viewOnly).toBe(true);
  });

  it('does not re-enable input when an unconfirmed take resolves after another window took over', async () => {
    let accept: (v: { owner: string; claim?: string | null; rev?: number }) => void = () => undefined;
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));

    act(() => h.emit('ses-1', { owner: 'operator', claim: 'other-window' }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(h.instances[0]?.viewOnly).toBe(true);

    await act(async () => accept({ owner: 'operator' }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(screen.queryByText(/you have control/)).toBeNull();
    expect(h.instances[0]?.viewOnly).toBe(true);
  });

  it('does not let a mismatched claim response grant control', async () => {
    let accept: (v: { owner: string; claim?: string | null; rev?: number }) => void = () => undefined;
    h.control.mockImplementationOnce(() => new Promise((resolve) => (accept = resolve)));
    render(<BrowserPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /take control/i }));

    await act(async () => accept({ owner: 'operator', claim: 'other-window', rev: 2 }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(screen.queryByText(/you have control/)).toBeNull();
    expect(h.instances[0]?.viewOnly).toBe(true);
  });

  it.each([
    { label: 'with stale rev', releaseResult: { owner: 'agent', claim: null, rev: 2 } },
    { label: 'without rev', releaseResult: { owner: 'agent' } },
  ])('does not let a delayed manual release response $label overwrite a newer stream operator frame', async ({ releaseResult }) => {
    render(<BrowserPanel />);
    await takeControl();
    act(() => h.emit('ses-1', { owner: 'operator', claim: takenClaim(), rev: 1 }));

    let acceptRelease: (v: { owner: string; claim?: string | null; rev?: number }) => void = () => undefined;
    h.control.mockImplementationOnce(() => new Promise((resolve) => (acceptRelease = resolve)));
    fireEvent.click(screen.getByRole('button', { name: /release control/i }));

    act(() => h.emit('ses-1', { owner: 'operator', claim: 'other-window', rev: 3 }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();

    await act(async () => acceptRelease(releaseResult));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(screen.queryByText(/agent has control/)).toBeNull();
    expect(h.instances[0]?.viewOnly).toBe(true);
  });

  it('ignores out-of-order stream events with stale rev values', async () => {
    render(<BrowserPanel />);
    await screen.findByRole('button', { name: /take control/i });

    act(() => h.emit('ses-1', { owner: 'agent', claim: null, rev: 0 }));
    expect(screen.getByText(/agent has control/)).toBeInTheDocument();

    act(() => h.emit('ses-1', { owner: 'operator', claim: 'other-window', rev: 3 }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();

    act(() => h.emit('ses-1', { owner: 'agent', claim: null, rev: 2 }));
    act(() => h.emit('ses-1', { owner: 'agent', claim: null, rev: 3 }));
    expect(screen.getByText(/operator has control/)).toBeInTheDocument();
    expect(screen.queryByText(/agent has control/)).toBeNull();

    act(() => h.emit('ses-1', { owner: 'agent', claim: null, rev: 4 }));
    expect(screen.getByText(/agent has control/)).toBeInTheDocument();
  });

  it('wraps error text instead of truncating it, and truncates normal status', async () => {
    h.start.mockResolvedValueOnce({ ok: false });
    render(<BrowserPanel />);
    const errorText = await screen.findByText(/could not start the browser \(is a run active\?\)/);
    expect(errorText).toHaveClass('whitespace-normal', 'break-words');
    expect(errorText).not.toHaveClass('truncate');
    expect(screen.getByRole('button', { name: /^connect$/i })).toHaveClass('flex-none');

    h.start.mockResolvedValueOnce({ ok: true, owner: 'agent' });
    fireEvent.click(screen.getByRole('button', { name: /^connect$/i }));
    const connected = await screen.findByText(/^connected/);
    expect(connected).toHaveClass('truncate');
    expect(connected).not.toHaveClass('whitespace-normal');
  });
});
