import { act } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

const h = vi.hoisted(() => ({
  sessionId: 'ses-1',
  apiObj: { device: { screenUrl: (id: string) => `ws://x/api/v1/ws/device/${id}` } },
}));
vi.mock('@/lib/api', () => ({ useApi: () => h.apiObj }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: h.sessionId }),
}));

import { DevicePanel } from './DevicePanel';

class FakeSocket {
  static OPEN = 1;
  static all: FakeSocket[] = [];
  readyState = 1;
  sent: string[] = [];
  onopen?: () => void;
  onclose?: () => void;
  onerror?: () => void;
  onmessage?: (ev: { data: ArrayBuffer }) => void;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }
}

const socket = (index: number) => {
  const found = FakeSocket.all[index];
  if (!found) throw new Error(`no socket ${index}`);
  return found;
};

describe('DevicePanel', () => {
  beforeEach(() => {
    h.sessionId = 'ses-1';
    FakeSocket.all = [];
    vi.stubGlobal('WebSocket', FakeSocket);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  const image = () => screen.getByAltText('Android device screen');

  const typeKey = () => fireEvent.keyDown(image(), { key: 'a' });

  const sendFrame = (index: number) => act(() => socket(index).onmessage?.({ data: new ArrayBuffer(1) }));

  const stubObjectUrls = () => {
    let made = 0;
    vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:frame-${++made}`);
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  };

  it('clears the last picture when the session changes', () => {
    stubObjectUrls();
    const { rerender } = render(<DevicePanel />);
    sendFrame(0);
    expect(image()).toHaveAttribute('src', 'blob:frame-1');

    h.sessionId = 'ses-2';
    rerender(<DevicePanel />);
    expect(image()).not.toHaveAttribute('src');
    sendFrame(1);
    expect(image()).toHaveAttribute('src', 'blob:frame-2');
  });

  it('keeps the last picture when the same session reconnects', () => {
    stubObjectUrls();
    render(<DevicePanel />);
    sendFrame(0);
    act(() => socket(0).onclose?.());
    fireEvent.click(screen.getByRole('button', { name: /reconnect/i }));
    expect(image()).toHaveAttribute('src', 'blob:frame-1');
  });

  it('sends no input to the next session until control is taken there', () => {
    const { rerender } = render(<DevicePanel />);
    act(() => socket(0).onopen?.());
    fireEvent.click(screen.getByRole('button', { name: /take control/i }));
    typeKey();
    expect(socket(0).sent).toHaveLength(1);

    h.sessionId = 'ses-2';
    rerender(<DevicePanel />);
    act(() => socket(1).onopen?.());
    typeKey();
    expect(socket(1).url).toContain('ses-2');
    expect(socket(1).sent).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: /take control/i }));
    typeKey();
    expect(socket(1).sent).toHaveLength(1);
  });

  it('ignores the old socket closing after the next one is live', () => {
    const { rerender } = render(<DevicePanel />);
    act(() => socket(0).onopen?.());
    h.sessionId = 'ses-2';
    rerender(<DevicePanel />);
    act(() => socket(1).onopen?.());
    act(() => {
      socket(0).onerror?.();
      socket(0).onclose?.();
    });
    expect(screen.getByText('live')).toBeInTheDocument();
  });

  it('still reports its own socket closing', () => {
    render(<DevicePanel />);
    act(() => socket(0).onopen?.());
    act(() => socket(0).onclose?.());
    expect(screen.getByText(/device not up yet/)).toBeInTheDocument();
  });

  const takeControl = () => {
    render(<DevicePanel />);
    act(() => socket(0).onopen?.());
    fireEvent.click(screen.getByRole('button', { name: /take control/i }));
  };
  const press = (init: KeyboardEventInit) => fireEvent.keyDown(screen.getByAltText('Android device screen'), init);

  it.each([
    ['Ctrl', { key: 'r', ctrlKey: true }],
    ['Cmd', { key: 'v', metaKey: true }],
    ['Alt', { key: 'd', altKey: true }],
    ['Ctrl', { key: 'Backspace', ctrlKey: true }],
  ])('leaves a key held with %s to the browser', (_name, init) => {
    takeControl();
    expect(press(init)).toBe(true);
    expect(socket(0).sent).toEqual([]);
  });

  it('sends plain keys and characters typed with AltGr to the device', () => {
    takeControl();
    expect(press({ key: 'r' })).toBe(false);
    expect(press({ key: '@', ctrlKey: true, altKey: true, modifierAltGraph: true })).toBe(false);
    expect(socket(0).sent.map((sent) => JSON.parse(sent))).toEqual([
      { type: 'text', text: 'r' },
      { type: 'text', text: '@' },
    ]);
  });

  it('ends control when its own socket closes', () => {
    takeControl();
    expect(screen.getByText(/you have control/)).toBeInTheDocument();

    act(() => {
      socket(0).close();
      socket(0).onclose?.();
    });
    expect(screen.queryByText(/you have control/)).not.toBeInTheDocument();
    expect(typeKey()).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: /reconnect/i }));
    act(() => socket(1).onopen?.());
    typeKey();
    expect(socket(1).sent).toEqual([]);
  });

  it('wraps the disconnected hint instead of truncating it, and truncates live status', () => {
    render(<DevicePanel />);
    act(() => socket(0).onclose?.());
    const hint = screen.getByText(/device not up yet/);
    expect(hint).toHaveClass('whitespace-normal', 'break-words');
    expect(hint).not.toHaveClass('truncate');
    expect(screen.getByRole('button', { name: /reconnect/i })).toHaveClass('flex-none');

    fireEvent.click(screen.getByRole('button', { name: /reconnect/i }));
    act(() => socket(1).onopen?.());
    const live = screen.getByText('live');
    expect(live).toHaveClass('truncate');
    expect(live).not.toHaveClass('whitespace-normal');
  });
});
