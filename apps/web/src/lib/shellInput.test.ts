import { describe, expect, it, vi } from 'vitest';
import { createShellInputSender } from './shellInput';

type Deferred = { resolve: () => void; reject: (err: unknown) => void };

function controlledSend() {
  const calls: string[] = [];
  const deferreds: Deferred[] = [];
  const send = vi.fn((data: string) => {
    calls.push(data);
    return new Promise<void>((resolve, reject) => {
      deferreds.push({ resolve, reject });
    });
  });
  return { send, calls, deferreds };
}

const settle = () => new Promise((r) => setTimeout(r, 0));

describe('createShellInputSender', () => {
  it('sends the first chunk at once', () => {
    const { send, calls } = controlledSend();
    const sender = createShellInputSender(send, vi.fn());
    sender.push('e');
    expect(calls).toEqual(['e']);
  });

  it('batches input typed during an in-flight request and sends it after, in order', async () => {
    const { send, calls, deferreds } = controlledSend();
    const sender = createShellInputSender(send, vi.fn());
    for (const ch of 'echo abcdef\r') sender.push(ch);

    expect(calls).toEqual(['e']);
    deferreds[0]?.resolve();
    await settle();
    expect(calls).toEqual(['e', 'cho abcdef\r']);

    sender.push('x');
    expect(calls).toHaveLength(2);
    deferreds[1]?.resolve();
    await settle();
    expect(calls).toEqual(['e', 'cho abcdef\r', 'x']);
    expect(calls.join('')).toBe('echo abcdef\rx');
  });

  it('reports a failure once and keeps later input in order without resending', async () => {
    const { send, calls, deferreds } = controlledSend();
    const onError = vi.fn();
    const sender = createShellInputSender(send, onError);
    sender.push('ab');
    sender.push('cd');
    sender.push('ef');

    deferreds[0]?.reject(new Error('boom'));
    await settle();
    expect(onError).toHaveBeenCalledTimes(1);
    expect(calls).toEqual(['ab', 'cdef']);

    sender.push('g');
    deferreds[1]?.resolve();
    await settle();
    expect(calls).toEqual(['ab', 'cdef', 'g']);
  });

  it('keeps going when send throws synchronously', async () => {
    const calls: string[] = [];
    let fail = true;
    const onError = vi.fn();
    const sender = createShellInputSender((data) => {
      calls.push(data);
      if (fail) {
        fail = false;
        throw new Error('sync');
      }
      return Promise.resolve();
    }, onError);
    sender.push('a');
    sender.push('b');
    await settle();
    expect(onError).toHaveBeenCalledTimes(1);
    expect(calls).toEqual(['a', 'b']);
  });

  it('drops pending input and stops sending once disposed', async () => {
    const { send, calls, deferreds } = controlledSend();
    const onError = vi.fn();
    const sender = createShellInputSender(send, onError);
    sender.push('a');
    sender.push('b');
    sender.dispose();
    sender.push('c');
    deferreds[0]?.reject(new Error('late'));
    await settle();
    expect(calls).toEqual(['a']);
    expect(onError).not.toHaveBeenCalled();
  });
});

describe('createShellInputSender idle tracking', () => {
  it('reports idle only when nothing is pending or in flight and calls onIdle once drained', async () => {
    const { send, deferreds } = controlledSend();
    const onIdle = vi.fn();
    const sender = createShellInputSender(send, vi.fn(), onIdle);
    expect(sender.isIdle()).toBe(true);
    sender.push('a');
    sender.push('b');
    expect(sender.isIdle()).toBe(false);
    deferreds[0]?.resolve();
    await settle();
    expect(onIdle).not.toHaveBeenCalled();
    deferreds[1]?.resolve();
    await settle();
    expect(sender.isIdle()).toBe(true);
    expect(onIdle).toHaveBeenCalledTimes(1);
  });

  it('clear drops pending input but lets the in-flight request finish', async () => {
    const { send, calls, deferreds } = controlledSend();
    const sender = createShellInputSender(send, vi.fn());
    sender.push('a');
    sender.push('b');
    sender.clear();
    deferreds[0]?.resolve();
    await settle();
    expect(calls).toEqual(['a']);
    expect(sender.isIdle()).toBe(true);
  });
});
