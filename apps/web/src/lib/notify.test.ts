import { afterEach, describe, expect, it, vi } from 'vitest';
import { browserNotify, notifyPermission, requestNotifyPermission } from './notify';

function fakeNotification(permission: NotificationPermission) {
  const all: FakeNotification[] = [];
  class FakeNotification {
    static permission = permission;
    static requestPermission = vi.fn(async () => permission);
    onclick: (() => void) | null = null;
    close = vi.fn();
    constructor(public title: string) {
      all.push(this);
    }
  }
  vi.stubGlobal('Notification', FakeNotification);
  return { all, requestPermission: FakeNotification.requestPermission };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('notification permission', () => {
  it('is unsupported without the browser class', async () => {
    fakeNotification('granted');
    Reflect.deleteProperty(window, 'Notification');
    expect(notifyPermission()).toBe('unsupported');
    expect(await requestNotifyPermission()).toBe('unsupported');
  });

  it('does not ask again after a denial', async () => {
    const { requestPermission } = fakeNotification('denied');
    expect(await requestNotifyPermission()).toBe('denied');
    expect(requestPermission).not.toHaveBeenCalled();
  });

  it('returns the current permission when asking fails', async () => {
    const { requestPermission } = fakeNotification('default');
    requestPermission.mockRejectedValue(new Error('blocked'));
    expect(await requestNotifyPermission()).toBe('default');
    expect(requestPermission).toHaveBeenCalledOnce();
  });
});

describe('browserNotify', () => {
  it('stays quiet while the tab has focus, unless it is forced', () => {
    const { all } = fakeNotification('granted');
    vi.spyOn(document, 'hasFocus').mockReturnValue(true);
    browserNotify('Question');
    expect(all).toHaveLength(0);
    browserNotify('Question', { force: true });
    expect(all.map((n) => n.title)).toEqual(['Question']);
  });

  it('focuses the window, runs the action and closes on a click', () => {
    const { all } = fakeNotification('granted');
    vi.spyOn(document, 'hasFocus').mockReturnValue(false);
    const focus = vi.spyOn(window, 'focus').mockImplementation(() => {});
    const onClick = vi.fn();
    browserNotify('Question', { onClick });
    all[0]!.onclick?.();
    expect(focus).toHaveBeenCalledOnce();
    expect(onClick).toHaveBeenCalledOnce();
    expect(all[0]!.close).toHaveBeenCalledOnce();
  });
});
