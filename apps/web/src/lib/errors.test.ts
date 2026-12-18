import { describe, expect, it } from 'vitest';
import { LIVE_RUN_CONFLICT, errorStatus, runConflictMessage } from './errors';

describe('errors', () => {
  it('reads the status from the http client error message', () => {
    expect(errorStatus(new Error('409 Conflict on /sessions/s/runs'))).toBe(409);
    expect(errorStatus(new Error('network down'))).toBeNull();
  });

  it('prefers a server detail when the error carries one', () => {
    const err = Object.assign(new Error('409 Conflict'), { status: 409, detail: 'this session is busy' });
    expect(runConflictMessage(err)).toBe('This session is busy');
  });

  it('falls back to a readable conflict message', () => {
    expect(runConflictMessage(new Error('409 Conflict on /x'))).toBe(LIVE_RUN_CONFLICT);
    expect(runConflictMessage(new Error('500 Internal Server Error on /x'))).toBeNull();
  });
});
