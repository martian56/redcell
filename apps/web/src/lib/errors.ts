export function errorStatus(err: unknown): number | null {
  const status = (err as { status?: unknown } | null)?.status;
  if (typeof status === 'number') return status;
  const msg = err instanceof Error ? err.message : '';
  const m = /^(\d{3})\b/.exec(msg);
  return m ? Number(m[1]) : null;
}

export function errorDetail(err: unknown): string | null {
  const detail = (err as { detail?: unknown } | null)?.detail;
  return typeof detail === 'string' && detail.trim() ? detail.trim() : null;
}

export function loginErrorMessage(err: unknown): string {
  const status = errorStatus(err);
  if (status === 401) return 'That username and password do not match.';
  if (status === 429) {
    const wait = (err as { retryAfter?: unknown }).retryAfter;
    if (typeof wait !== 'number') return 'Too many attempts. Wait a minute and try again.';
    return `Too many attempts. Try again in ${wait} ${wait === 1 ? 'second' : 'seconds'}.`;
  }
  if (status === null || (status >= 502 && status <= 504)) {
    return 'Could not reach the server. It may be restarting, so try again in a moment.';
  }
  return 'The server could not sign you in. Try again in a moment.';
}

export const LIVE_RUN_CONFLICT = 'This session already has a run in progress. Stop it or wait for it to finish.';

export function runConflictMessage(err: unknown): string | null {
  if (errorStatus(err) !== 409) return null;
  const detail = errorDetail(err);
  if (!detail) return LIVE_RUN_CONFLICT;
  return detail.charAt(0).toUpperCase() + detail.slice(1);
}
