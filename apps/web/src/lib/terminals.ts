import { FitAddon } from '@xterm/addon-fit';
import { Terminal as XTerm } from '@xterm/xterm';
import { apiClient, apiMode } from '@/lib/api';
import type { Shell } from '@redcell/api-client';
import { errorStatus } from '@/lib/errors';
import { trackLink } from '@/lib/liveLink';
import { queryClient } from '@/lib/query';
import { createShellInputSender, type ShellInputSender } from '@/lib/shellInput';

export type TerminalEntry = {
  el: HTMLDivElement;
  term: XTerm;
  fit: FitAddon;
};

type InternalEntry = TerminalEntry & { inputEnabled: boolean; teardown: (keepInput: boolean) => void };

const registry = new Map<string, InternalEntry>();

type InputSlot = { sender: ShellInputSender; attached: boolean };

const inputs = new Map<string, InputSlot>();

function attachInput(shellId: string): ShellInputSender {
  const existing = inputs.get(shellId);
  if (existing) {
    existing.attached = true;
    return existing.sender;
  }
  const slot: InputSlot = {
    attached: true,
    sender: createShellInputSender(
      (data) => apiClient.shells.write(shellId, data),
      (err) => {
        const status = errorStatus(err);
        if (status === 404 || status === 409) slot.sender.clear();
        if (status === 409) void queryClient.invalidateQueries({ queryKey: ['shells'] });
      },
      () => {
        if (!slot.attached && inputs.get(shellId) === slot) inputs.delete(shellId);
      },
    ),
  };
  inputs.set(shellId, slot);
  return slot.sender;
}

function detachInput(shellId: string, dropPending: boolean): void {
  const slot = inputs.get(shellId);
  if (!slot) return;
  slot.attached = false;
  if (dropPending) slot.sender.dispose();
  if (dropPending || slot.sender.isIdle()) inputs.delete(shellId);
}

export function shellInputsInUse(): string[] {
  return [...inputs.keys()];
}

const THEME = {
  background: '#000000',
  foreground: '#c6cdd8',
  cursor: '#ff3344',
  cursorAccent: '#000000',
  selectionBackground: 'rgba(255,51,68,0.30)',
  black: '#0b0e13',
  red: '#ff4d5e',
  green: '#31d0c0',
  yellow: '#ffcf4a',
  blue: '#5ab0ff',
  magenta: '#ff7ad9',
  cyan: '#5ee0d0',
  white: '#eef3fa',
  brightBlack: '#5f7286',
  brightRed: '#ff6b7a',
  brightGreen: '#4de0d0',
  brightYellow: '#ffd76a',
  brightBlue: '#7ac0ff',
  brightMagenta: '#ff9ae0',
  brightCyan: '#7ef0e2',
  brightWhite: '#ffffff',
};

async function savedOutput(shellId: string): Promise<string> {
  const cached = queryClient.getQueriesData<Shell[]>({ queryKey: ['shells'] });
  const shell = cached.flatMap(([, list]) => list ?? []).find((s) => s.id === shellId);
  if (!shell) return '';
  const fresh = await apiClient.shells.list(shell.sessionId);
  return fresh.find((s) => s.id === shellId)?.buffer ?? '';
}

const REMEMBERED = 4096;
const REFILL_LIMIT_MS = 10_000;

export function notYetIn(saved: string, chunks: string): string {
  const back = new Array<number>(chunks.length).fill(0);
  for (let i = 1, n = 0; i < chunks.length; i += 1) {
    while (n > 0 && chunks[i] !== chunks[n]) n = back[n - 1]!;
    if (chunks[i] === chunks[n]) n += 1;
    back[i] = n;
  }
  let n = 0;
  for (let i = Math.max(0, saved.length - chunks.length); i < saved.length; i += 1) {
    while (n > 0 && (n === chunks.length || saved[i] !== chunks[n])) n = back[n - 1]!;
    if (saved[i] === chunks[n]) n += 1;
  }
  return chunks.slice(n);
}

function withTimeout<T>(work: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timed out')), ms);
    work.then(resolve, reject).finally(() => clearTimeout(timer));
  });
}

export function acquireTerminal(shellId: string, prompt: string, buffer?: string): TerminalEntry {
  const existing = registry.get(shellId);
  if (existing) return existing;

  const el = document.createElement('div');
  el.className = 'h-full w-full';

  const term = new XTerm({
    convertEol: true,
    cursorBlink: true,
    fontFamily: 'ui-monospace, "JetBrains Mono", Menlo, Consolas, "Liberation Mono", monospace',
    fontSize: 12.5,
    lineHeight: 1.25,
    theme: THEME,
  });
  const fit = new FitAddon();
  term.loadAddon(fit);
  term.open(el);

  let shown = '';
  let trimmed = false;
  const print = (text: string) => {
    if (!text) return;
    term.write(text);
    shown += text;
    trimmed ||= shown.length > REMEMBERED;
    shown = shown.slice(-REMEMBERED);
  };

  if (buffer) {
    print(buffer);
  } else if (apiMode === 'mock') {
    term.write(`\x1b[38;5;43m${prompt}\x1b[0m:~$ `);
  }

  let disposed = false;
  let held: string[] | null = null;
  let refills = 0;
  const refill = async () => {
    const mine = ++refills;
    held ??= [];
    let saved = '';
    try {
      saved = await withTimeout(savedOutput(shellId), REFILL_LIMIT_MS);
    } finally {
      if (!disposed && mine === refills) {
        const live = held.join('');
        held = null;
        if (saved) {
          const at = trimmed ? saved.lastIndexOf(shown) : saved.startsWith(shown) ? 0 : -1;
          if (at < 0) {
            term.reset();
            print(saved);
          } else {
            print(saved.slice(at + shown.length));
          }
        }
        print(notYetIn(saved, live));
      }
    }
  };
  const link = trackLink(`shell:${shellId}`, refill);
  const unsub = apiClient.shellIO.subscribe(
    shellId,
    (chunk) => {
      if (held) held.push(chunk);
      else print(chunk);
    },
    link.report,
  );

  const input = attachInput(shellId);

  const onData = term.onData((data) => {
    if (!entry.inputEnabled) return;
    input.push(data);
    if (apiMode !== 'mock') return;
    if (data === '\r') term.write(`\r\n\x1b[38;5;43m${prompt}\x1b[0m:~$ `);
    else if (data === '\x7f') term.write('\b \b');
    else term.write(data);
  });

  const entry: InternalEntry = {
    el,
    term,
    fit,
    inputEnabled: true,
    teardown: (keepInput) => {
      onData.dispose();
      detachInput(shellId, !keepInput);
      disposed = true;
      unsub();
      link.release();
      term.dispose();
      el.remove();
    },
  };
  registry.set(shellId, entry);
  return entry;
}

export function setTerminalInput(shellId: string, enabled: boolean): void {
  const entry = registry.get(shellId);
  if (!entry || entry.inputEnabled === enabled) return;
  entry.inputEnabled = enabled;
  entry.term.options.disableStdin = !enabled;
  entry.term.options.cursorBlink = enabled;
}

export function disposeTerminal(shellId: string, { keepInput = false }: { keepInput?: boolean } = {}): void {
  const entry = registry.get(shellId);
  if (!entry) {
    if (!keepInput) detachInput(shellId, true);
    return;
  }
  entry.teardown(keepInput);
  registry.delete(shellId);
}

export function reapTerminals(keep: Iterable<string>): void {
  const alive = new Set(keep);
  for (const id of [...registry.keys()]) {
    if (!alive.has(id)) disposeTerminal(id, { keepInput: true });
  }
}
