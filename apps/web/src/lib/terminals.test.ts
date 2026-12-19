import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => {
  const handlers: ((data: string) => void)[] = [];
  const terms: { options: Record<string, unknown> }[] = [];
  const write = vi.fn(async (_id: string, _data: string): Promise<void> => undefined);
  const invalidate = vi.fn();
  return { handlers, terms, write, invalidate };
});

vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    options: Record<string, unknown>;
    constructor(opts: Record<string, unknown>) {
      this.options = { ...opts };
      h.terms.push(this);
    }
    loadAddon() {}
    open() {}
    write() {}
    dispose() {}
    onData(cb: (data: string) => void) {
      h.handlers.push(cb);
      return { dispose: () => undefined };
    }
  },
}));
vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit() {} } }));
vi.mock('@/lib/api', () => ({
  apiMode: 'http',
  apiClient: {
    shells: { write: h.write },
    shellIO: { subscribe: () => () => undefined },
  },
}));
vi.mock('@/lib/query', () => ({ queryClient: { invalidateQueries: h.invalidate } }));

import { acquireTerminal, disposeTerminal, reapTerminals, setTerminalInput, shellInputsInUse } from './terminals';

beforeEach(() => {
  disposeTerminal('sh-1');
  disposeTerminal('sh-2');
  h.handlers.length = 0;
  h.terms.length = 0;
  h.write.mockReset();
  h.write.mockImplementation(async () => undefined);
  h.invalidate.mockClear();
});

describe('setTerminalInput', () => {
  it('sends typed input while the shell is usable', () => {
    acquireTerminal('sh-1', 'root@target');
    h.handlers[0]?.('id\r');
    expect(h.write).toHaveBeenCalledWith('sh-1', 'id\r');
  });

  it('stops input and write calls once the shell is closed', () => {
    acquireTerminal('sh-1', 'root@target', 'old output');
    setTerminalInput('sh-1', false);

    expect(h.handlers).toHaveLength(1);
    expect(h.terms[0]?.options.disableStdin).toBe(true);
    h.handlers[0]?.('id\r');
    expect(h.write).not.toHaveBeenCalled();
  });

  it('keeps the same terminal instance when the shell closes', () => {
    const first = acquireTerminal('sh-1', 'root@target', 'old output');
    setTerminalInput('sh-1', false);
    expect(acquireTerminal('sh-1', 'root@target')).toBe(first);
    expect(h.terms).toHaveLength(1);
  });
});

describe('terminal input ordering', () => {
  const settle = () => new Promise((r) => setTimeout(r, 0));

  function holdWrites() {
    const release: (() => void)[] = [];
    const fail: ((err: unknown) => void)[] = [];
    h.write.mockImplementation(
      () =>
        new Promise<void>((resolve, reject) => {
          release.push(resolve);
          fail.push(reject);
        }),
    );
    return { release, fail };
  }

  it('sends fast typing in order, one request at a time', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    for (const ch of 'echo abcdef') h.handlers[0]?.(ch);

    expect(h.write.mock.calls).toEqual([['sh-1', 'e']]);
    release[0]?.();
    await settle();
    expect(h.write.mock.calls).toEqual([
      ['sh-1', 'e'],
      ['sh-1', 'cho abcdef'],
    ]);
  });

  it('keeps a separate queue for each shell', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    acquireTerminal('sh-2', 'root@other');
    h.handlers[0]?.('a');
    h.handlers[1]?.('x');
    h.handlers[0]?.('b');
    h.handlers[1]?.('y');

    expect(h.write.mock.calls).toEqual([
      ['sh-1', 'a'],
      ['sh-2', 'x'],
    ]);
    release[1]?.();
    await settle();
    expect(h.write.mock.calls.slice(2)).toEqual([['sh-2', 'y']]);
    release[0]?.();
    await settle();
    expect(h.write.mock.calls.slice(3)).toEqual([['sh-1', 'b']]);
  });

  it('keeps later input in order after a failed request', async () => {
    const { fail } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    h.handlers[0]?.('a');
    h.handlers[0]?.('b');
    h.handlers[0]?.('c');

    fail[0]?.(Object.assign(new Error('500 boom'), { status: 500 }));
    await settle();
    expect(h.invalidate).not.toHaveBeenCalled();
    expect(h.write.mock.calls).toEqual([
      ['sh-1', 'a'],
      ['sh-1', 'bc'],
    ]);
  });

  it('refreshes shells on a 409 and drops input the closed shell cannot take', async () => {
    const { fail } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    h.handlers[0]?.('a');
    h.handlers[0]?.('b');

    fail[0]?.(Object.assign(new Error('409 closed'), { status: 409 }));
    await settle();
    expect(h.invalidate).toHaveBeenCalledWith({ queryKey: ['shells'] });
    expect(h.write.mock.calls).toEqual([['sh-1', 'a']]);
  });

  it('keeps flushing typed input after the terminal of a live shell is reaped', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    h.handlers[0]?.('a');
    h.handlers[0]?.('b');
    reapTerminals([]);

    release[0]?.();
    await settle();
    expect(h.write.mock.calls).toEqual([
      ['sh-1', 'a'],
      ['sh-1', 'b'],
    ]);
    expect(shellInputsInUse()).toEqual(['sh-1']);

    release[1]?.();
    await settle();
    expect(shellInputsInUse()).toEqual([]);
  });

  it('reuses the in-flight sender when a reaped terminal is recreated', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    h.handlers[0]?.('a');
    reapTerminals([]);

    acquireTerminal('sh-1', 'root@target');
    h.handlers[1]?.('b');
    expect(h.write.mock.calls).toEqual([['sh-1', 'a']]);

    release[0]?.();
    await settle();
    expect(h.write.mock.calls).toEqual([
      ['sh-1', 'a'],
      ['sh-1', 'b'],
    ]);
    release[1]?.();
    await settle();
    expect(shellInputsInUse()).toEqual(['sh-1']);
  });

  it('forgets an idle sender once its terminal is reaped', () => {
    acquireTerminal('sh-1', 'root@target');
    expect(shellInputsInUse()).toEqual(['sh-1']);
    reapTerminals([]);
    expect(shellInputsInUse()).toEqual([]);
  });

  it('drops queued input when the terminal is disposed', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'root@target');
    h.handlers[0]?.('a');
    h.handlers[0]?.('b');
    disposeTerminal('sh-1');
    release[0]?.();
    await settle();
    expect(h.write.mock.calls).toEqual([['sh-1', 'a']]);
    expect(shellInputsInUse()).toEqual([]);
  });
});
