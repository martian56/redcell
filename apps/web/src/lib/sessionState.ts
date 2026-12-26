import type { Session } from '@redcell/api-client';

type Stateful = Pick<Session, 'status' | 'runStatus' | 'waitingRunId'>;

export interface SessionState {
  label: string;
  tone: '' | 'live' | 'waiting';
  dot: 'live' | 'waiting' | 'paused' | 'done';
}

export function hasLiveRun(s: Stateful): boolean {
  return s.runStatus === 'running' || s.runStatus === 'queued' || s.runStatus === 'paused';
}

export function sessionGroup(s: Stateful): 'planning' | 'active' | 'idle' | 'archived' {
  if (s.status !== 'active') return s.status;
  return hasLiveRun(s) ? 'active' : 'idle';
}

export function sessionState(s: Stateful): SessionState {
  if (s.waitingRunId) return { label: 'Waiting for you', tone: 'waiting', dot: 'waiting' };
  if (s.runStatus === 'running') return { label: 'Running', tone: 'live', dot: 'live' };
  if (s.runStatus === 'queued') return { label: 'Queued', tone: '', dot: 'paused' };
  if (s.runStatus === 'paused') return { label: 'Paused', tone: '', dot: 'paused' };
  if (s.status === 'archived') return { label: 'Archived', tone: '', dot: 'done' };
  if (s.status === 'planning') return { label: 'Planning', tone: '', dot: 'done' };
  return { label: s.runStatus ? `Idle · ${s.runStatus}` : 'Idle', tone: '', dot: 'done' };
}
