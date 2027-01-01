import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => {
  const handlers: ((data: string) => void)[] = [];
  const terms: { options: Record<string, unknown> }[] = [];
  const write = vi.fn(async (_id: string, _data: string): Promise<void> => undefined);
  const invalidate = vi.fn();
  const written: string[] = [];
  const link: { cb?: (chunk: string, end?: number, stream?: string) => void; onLink?: (up: boolean) => void } = {};
  const list = vi.fn(async (_sessionId: string): Promise<unknown[]> => []);
  const bufferLines: { text: string; isWrapped?: boolean }[] = [];
  return { handlers, terms, write, invalidate, written, link, list, bufferLines };
});

vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    options: Record<string, unknown>;
    buffer = {
      active: {
        get length() {
          return h.bufferLines.length;
        },
        getLine(i: number) {
          const row = h.bufferLines[i];
          if (!row) return undefined;
          return {
            isWrapped: Boolean(row.isWrapped),
            length: row.text.length,
            getCell: (x: number) => ({ getWidth: () => 1, getChars: () => row.text[x] ?? '' }),
            translateToString: (trimRight = false) => (trimRight ? row.text.replace(/\s+$/, '') : row.text),
          };
        },
      },
    };
    constructor(opts: Record<string, unknown>) {
      this.options = { ...opts };
      h.terms.push(this);
    }
    loadAddon() {}
    open() {}
    write(text: string, done?: () => void) {
      h.written.push(text);
      done?.();
    }
    reset() {
      h.written.length = 0;
    }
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
    shells: { write: h.write, list: h.list },
    shellIO: {
      subscribe: (_id: string, cb: (chunk: string, end?: number, stream?: string) => void, onLink: (up: boolean) => void) => {
        h.link.cb = cb;
        h.link.onLink = onLink;
        return () => undefined;
      },
    },
  },
}));
vi.mock('@/lib/query', () => ({
  queryClient: {
    invalidateQueries: h.invalidate,
  },
}));

import { acquireTerminal, disposeTerminal, notYetIn, readTerminalText, reapTerminals, setTerminalInput, shellInputsInUse } from './terminals';

beforeEach(() => {
  disposeTerminal('sh-1');
  disposeTerminal('sh-2');
  h.handlers.length = 0;
  h.terms.length = 0;
  h.write.mockReset();
  h.write.mockImplementation(async () => undefined);
  h.invalidate.mockClear();
  h.written.length = 0;
  h.list.mockReset();
  h.list.mockImplementation(async () => []);
  h.bufferLines.length = 0;
});

describe('setTerminalInput', () => {
  it('sends typed input while the shell is usable', () => {
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    h.handlers[0]?.('id\r');
    expect(h.write).toHaveBeenCalledWith('sh-1', 'id\r');
  });

  it('stops input and write calls once the shell is closed', () => {
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'old output' });
    setTerminalInput('sh-1', false);

    expect(h.handlers).toHaveLength(1);
    expect(h.terms[0]?.options.disableStdin).toBe(true);
    h.handlers[0]?.('id\r');
    expect(h.write).not.toHaveBeenCalled();
  });

  it('keeps the same terminal instance when the shell closes', () => {
    const first = acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'old output' });
    setTerminalInput('sh-1', false);
    expect(acquireTerminal('sh-1', 'ses-1', 'root@target')).toBe(first);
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
    acquireTerminal('sh-1', 'ses-1', 'root@target');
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
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    acquireTerminal('sh-2', 'ses-1', 'root@other');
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
    acquireTerminal('sh-1', 'ses-1', 'root@target');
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
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    h.handlers[0]?.('a');
    h.handlers[0]?.('b');

    fail[0]?.(Object.assign(new Error('409 closed'), { status: 409 }));
    await settle();
    expect(h.invalidate).toHaveBeenCalledWith({ queryKey: ['shells'] });
    expect(h.write.mock.calls).toEqual([['sh-1', 'a']]);
  });

  it('keeps flushing typed input after the terminal of a live shell is reaped', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'ses-1', 'root@target');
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
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    h.handlers[0]?.('a');
    reapTerminals([]);

    acquireTerminal('sh-1', 'ses-1', 'root@target');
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
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    expect(shellInputsInUse()).toEqual(['sh-1']);
    reapTerminals([]);
    expect(shellInputsInUse()).toEqual([]);
  });

  it('drops queued input when the terminal is disposed', async () => {
    const { release } = holdWrites();
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    h.handlers[0]?.('a');
    h.handlers[0]?.('b');
    disposeTerminal('sh-1');
    release[0]?.();
    await settle();
    expect(h.write.mock.calls).toEqual([['sh-1', 'a']]);
    expect(shellInputsInUse()).toEqual([]);
  });
});

describe('after a dropped connection', () => {
  const settle = () => new Promise((r) => setTimeout(r, 0));

  it('fills in the output that was missed without repeating any', async () => {
    let answer: (shells: unknown[]) => void = () => undefined;
    h.list.mockImplementation(() => new Promise((r) => (answer = r)));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n' });
    h.link.onLink?.(false);
    h.link.onLink?.(true);
    h.link.cb?.('three\n');
    h.link.cb?.('four\n');
    expect(h.written.join('')).toBe('one\n');
    answer([{ id: 'sh-1', buffer: 'one\ntwo\nthree\n' }]);
    await settle();
    expect(h.list).toHaveBeenCalledWith('ses-1');
    expect(h.written.join('')).toBe('one\ntwo\nthree\nfour\n');
    h.link.cb?.('five\n');
    expect(h.written.join('')).toBe('one\ntwo\nthree\nfour\nfive\n');
  });

  it('keeps the screen and the new output when the saved output cannot be loaded', async () => {
    h.list.mockRejectedValue(new Error('500'));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n' });
    h.link.onLink?.(true);
    h.link.cb?.('two\n');
    await settle();
    expect(h.written.join('')).toBe('one\ntwo\n');
  });

  it('tries again when the saved output could not be loaded', async () => {
    vi.useFakeTimers();
    h.list.mockRejectedValueOnce(new Error('503'));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n' });
    h.link.onLink?.(true);
    h.link.cb?.('three\n');
    await vi.advanceTimersByTimeAsync(0);
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'one\ntwo\nthree\n' }]);
    await vi.advanceTimersByTimeAsync(1000);
    vi.useRealTimers();
    expect(h.written.join('')).toBe('one\ntwo\nthree\n');
  });

  it('does not hold new output back when the request hangs', async () => {
    vi.useFakeTimers();
    h.list.mockImplementation(() => new Promise(() => undefined));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n' });
    h.link.onLink?.(true);
    h.link.cb?.('two\n');
    await vi.advanceTimersByTimeAsync(10_000);
    vi.useRealTimers();
    expect(h.written.join('')).toBe('one\ntwo\n');
  });

  it('uses the newest saved output when the connection drops again during a refill', async () => {
    const answers: ((shells: unknown[]) => void)[] = [];
    h.list.mockImplementation(() => new Promise((r) => answers.push(r)));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n' });
    h.link.onLink?.(true);
    h.link.onLink?.(false);
    h.link.onLink?.(true);
    answers[0]!([{ id: 'sh-1', buffer: 'one\n' }]);
    await settle();
    answers[1]!([{ id: 'sh-1', buffer: 'one\ntwo\n' }]);
    await settle();
    expect(h.written.join('')).toBe('one\ntwo\n');
  });

  it('keeps older lines on screen that the server no longer has', async () => {
    const early = 'early\n';
    const recent = Array.from({ length: 900 }, (_, i) => `line ${i}\n`).join('');
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: `${recent}missed\n` }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: early + recent });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe(`${early}${recent}missed\n`);
  });

  it('finds the repeated part of long output quickly', () => {
    const n = 65_536;
    const chunks = `${'a'.repeat(n / 2)}b${'a'.repeat(n / 2 - 1)}`;
    const started = performance.now();
    expect(notYetIn('a'.repeat(n), chunks)).toBe(chunks.slice(n / 2));
    expect(performance.now() - started).toBeLessThan(1000);
    expect(notYetIn('xabab', 'ababc')).toBe('c');
    expect(notYetIn('abc', 'abc')).toBe('');
    expect(notYetIn('', 'abc')).toBe('abc');
  });
});

describe('output with stream positions', () => {
  const settle = () => new Promise((r) => setTimeout(r, 0));

  function holdLists() {
    const answers: ((shells: unknown[]) => void)[] = [];
    h.list.mockImplementation(() => new Promise((r) => answers.push(r)));
    return answers;
  }

  it('keeps a line that repeats right after the saved output was read', async () => {
    const answers = holdLists();
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104 });
    h.link.onLink?.(true);
    h.link.cb?.('one\n', 108);
    answers[0]!([{ id: 'sh-1', buffer: 'one\n', bufferEnd: 104 }]);
    await settle();
    expect(h.written.join('')).toBe('one\none\n');
  });

  it('skips a chunk that arrives after the saved output already had it', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'one\ntwo\n', bufferEnd: 108 }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104 });
    h.link.onLink?.(true);
    await settle();
    h.link.cb?.('two\n', 108);
    h.link.cb?.('two\n', 112);
    expect(h.written.join('')).toBe('one\ntwo\ntwo\n');
  });

  it('fills in output produced before the first connection', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'first\n', bufferEnd: 106 }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: '' });
    h.link.onLink?.(true);
    await settle();
    h.link.cb?.('second\n', 113);
    expect(h.written.join('')).toBe('first\nsecond\n');
  });

  it('counts positions in bytes', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: '\u00e9\u00e9\u20ac', bufferEnd: 107 }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: '\u00e9', end: 102 });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe('\u00e9\u00e9\u20ac');
  });

  it('keeps the screen when the saved output starts after it', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'late\n', bufferEnd: 900 }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'early\n', end: 106 });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe('early\nlate\n');
  });

  it('does not repeat output whose position moved ahead', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'before-during', bufferEnd: 2_000_013 }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'during', end: 1_000_006 });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe('before-during');
    h.link.cb?.('-after', 2_000_019);
    expect(h.written.join('')).toBe('before-during-after');
  });

  it('adds only the missed part of long output whose position moved ahead', async () => {
    const early = 'early\n';
    const recent = Array.from({ length: 900 }, (_, i) => `line ${i}\n`).join('');
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: `${recent}missed\n`, bufferEnd: 2_000_000 }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: early + recent, end: 1_000_000 });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe(`${early}${recent}missed\n`);
  });

  it('puts missed output in order when an earlier refill failed', async () => {
    vi.useFakeTimers();
    h.list.mockRejectedValueOnce(new Error('503'));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104 });
    h.link.onLink?.(true);
    h.link.cb?.('three\n', 114);
    await vi.advanceTimersByTimeAsync(0);
    expect(h.written.join('')).toBe('one\nthree\n');
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'one\ntwo\nthree\n', bufferEnd: 114 }]);
    await vi.advanceTimersByTimeAsync(1000);
    vi.useRealTimers();
    expect(h.written.join('')).toBe('one\ntwo\nthree\n');
  });

  it('shows new output when a new stream starts below the previous position', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'after\n', bufferEnd: 56, bufferStream: 's2' }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'before\n', end: 500, stream: 's1' });
    h.link.cb?.('after\n', 56, 's2');
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe('before\nafter\n');
  });

  it('refills from zero without repeating when handover changes stream', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'before-during', bufferEnd: 1013, bufferStream: 'r1' }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'during', end: 2006, stream: 'm1' });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe('before-during');
    h.link.cb?.('-after', 1019, 'r1');
    expect(h.written.join('')).toBe('before-during-after');
  });

  it('does not repeat held output when the stream changes during a refill', async () => {
    const answers = holdLists();
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104, stream: 's1' });
    h.link.onLink?.(true);
    h.link.cb?.('two\n', 108, 's1');
    h.link.cb?.('three\n', 1000, 's2');
    h.link.cb?.('four\n', 1005, 's2');
    answers[0]!([{ id: 'sh-1', buffer: 'one\ntwo\nthree\n', bufferEnd: 1000, bufferStream: 's2' }]);
    await settle();
    expect(h.written.join('')).toBe('one\ntwo\nthree\nfour\n');
  });

  it('keeps held output of the old stream that the server lost', async () => {
    const answers = holdLists();
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104, stream: 's1' });
    h.link.onLink?.(true);
    h.link.cb?.('two\n', 108, 's1');
    answers[0]!([{ id: 'sh-1', buffer: 'three\n', bufferEnd: 1000, bufferStream: 's2' }]);
    await settle();
    expect(h.written.join('')).toBe('one\ntwo\nthree\n');
  });

  it('shows a stream that starts after the saved output was read', async () => {
    const answers = holdLists();
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104, stream: 's1' });
    h.link.onLink?.(true);
    h.link.cb?.('three\n', 50, 's2');
    answers[0]!([{ id: 'sh-1', buffer: 'one\ntwo\n', bufferEnd: 108, bufferStream: 's1' }]);
    await settle();
    expect(h.written.join('')).toBe('one\ntwo\nthree\n');
  });

  it('keeps held output of a third stream that starts at a lower position', async () => {
    const answers = holdLists();
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104, stream: 's1' });
    h.link.onLink?.(true);
    h.link.cb?.('three\n', 50, 's3');
    answers[0]!([{ id: 'sh-1', buffer: 'one\ntwo\n', bufferEnd: 108, bufferStream: 's2' }]);
    await settle();
    expect(h.written.join('')).toBe('one\ntwo\nthree\n');
  });

  it('fills in missed output when a new stream starts after a failed refill', async () => {
    vi.useFakeTimers();
    h.list.mockRejectedValueOnce(new Error('503'));
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'one\n', end: 104, stream: 's1' });
    h.link.onLink?.(true);
    await vi.advanceTimersByTimeAsync(0);
    h.link.cb?.('three\n', 1000, 's2');
    h.list.mockResolvedValue([
      { id: 'sh-1', buffer: 'one\ntwo\nthree\n', bufferEnd: 1000, bufferStream: 's2' },
    ]);
    await vi.advanceTimersByTimeAsync(1000);
    vi.useRealTimers();
    expect(h.written.join('')).toBe('one\ntwo\nthree\n');
  });

  it('keeps the screen when a new stream has none of the older output', async () => {
    h.list.mockResolvedValue([{ id: 'sh-1', buffer: 'new\n', bufferEnd: 5000, bufferStream: 's2' }]);
    acquireTerminal('sh-1', 'ses-1', 'root@target', { text: 'old\n', end: 104, stream: 's1' });
    h.link.onLink?.(true);
    await settle();
    expect(h.written.join('')).toBe('old\nnew\n');
  });
});

describe('readTerminalText', () => {
  it('returns empty string when no terminal is registered', async () => {
    expect(await readTerminalText('missing')).toBe('');
  });

  it('joins wrapped lines, preserves scrollback, and trims trailing blank lines', async () => {
    acquireTerminal('sh-1', 'ses-1', 'root@target');
    h.bufferLines.push(
      { text: 'scrollback line   ' },
      { text: 'very long ' },
      { text: 'wrapped output   ', isWrapped: true },
      { text: 'last line' },
      { text: '   ' },
      { text: '' },
    );
    expect(await readTerminalText('sh-1')).toBe('scrollback line\nvery long wrapped output\nlast line');
  });
});
