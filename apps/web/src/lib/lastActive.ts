import type { Session } from '@redcell/api-client';

type Dated = Pick<Session, 'createdAt' | 'lastActiveAt'>;

export function lastActive(s: Dated): string {
  return s.lastActiveAt ?? s.createdAt;
}

export function newestActivityFirst<T extends Dated>(sessions: readonly T[]): T[] {
  return [...sessions].sort((a, b) => Date.parse(lastActive(b)) - Date.parse(lastActive(a)));
}
