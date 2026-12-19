import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => {
  const handlers: ((data: string) => void)[] = [];
  const terms: { options: Record<string, unknown> }[] = [];
  const write = vi.fn(async () => undefined);
  return { handlers, terms, write };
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
vi.mock('@/lib/query', () => ({ queryClient: { invalidateQueries: vi.fn() } }));

import { acquireTerminal, disposeTerminal, setTerminalInput } from './terminals';

beforeEach(() => {
  disposeTerminal('sh-1');
  h.handlers.length = 0;
  h.terms.length = 0;
  h.write.mockClear();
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
