import type { Shell } from '@redcell/api-client';

export function isShellClosed(shell: Pick<Shell, 'status'>): boolean {
  return shell.status === 'closed';
}

export function isShellUsable(shell: Pick<Shell, 'status'>): boolean {
  return !isShellClosed(shell);
}

export function orderShells<T extends Pick<Shell, 'status'>>(shells: readonly T[]): T[] {
  const running = shells.filter((s) => s.status === 'running');
  const rest = shells.filter((s) => s.status !== 'running');
  return [...running, ...rest];
}

export function defaultShell<T extends Pick<Shell, 'status'>>(shells: readonly T[]): T | undefined {
  return shells.find((s) => s.status === 'running') ?? shells[0];
}
