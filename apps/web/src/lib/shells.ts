import type { Shell } from '@redcell/api-client';

export function isShellClosed(shell: Pick<Shell, 'status'>): boolean {
  return shell.status === 'closed';
}

export function isShellUsable(shell: Pick<Shell, 'status'>): boolean {
  return !isShellClosed(shell);
}

export function orderShells<T extends Pick<Shell, 'status'>>(shells: readonly T[]): T[] {
  const running = shells.filter((s) => s.status === 'running');
  const open = shells.filter((s) => s.status !== 'running' && isShellUsable(s));
  const closed = shells.filter(isShellClosed);
  return [...running, ...open, ...closed];
}

export function defaultShell<T extends Pick<Shell, 'status'>>(shells: readonly T[]): T | undefined {
  return shells.find((s) => s.status === 'running') ?? shells.find(isShellUsable) ?? shells[0];
}
