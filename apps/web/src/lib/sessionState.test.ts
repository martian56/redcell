import { describe, expect, it } from 'vitest';
import type { RunStatus, SessionStatus } from '@redcell/api-client';
import { hasLiveRun, sessionGroup, sessionState } from './sessionState';

const s = (status: SessionStatus, runStatus?: RunStatus, waitingRunId?: string) => ({ status, runStatus, waitingRunId });

describe('session state', () => {
  it.each([
    [s('active', 'running'), 'Running', 'active'],
    [s('active', 'running', 'run-1'), 'Waiting for you', 'active'],
    [s('active', 'queued'), 'Queued', 'active'],
    [s('active', 'paused'), 'Paused', 'active'],
    [s('active', 'completed'), 'Idle · completed', 'idle'],
    [s('active', 'stopped'), 'Idle · stopped', 'idle'],
    [s('active', 'failed'), 'Idle · failed', 'idle'],
    [s('active'), 'Idle', 'idle'],
    [s('planning'), 'Planning', 'planning'],
    [s('archived', 'completed'), 'Archived', 'archived'],
    [s('archived', 'running'), 'Running', 'active'],
    [s('archived', 'paused'), 'Paused', 'active'],
  ])('%o reads %s', (session, label, group) => {
    expect(sessionState(session).label).toBe(label);
    expect(sessionGroup(session)).toBe(group);
    expect(hasLiveRun(session)).toBe(group === 'active');
  });
});
