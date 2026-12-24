import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, type Location, type NavigateFunction } from 'react-router-dom';

export type UrlHistory = 'push' | 'replace';

export interface UrlStateOptions<T> {
  default: T;
  parse?: (raw: string) => T | undefined;
  serialize?: (value: T) => string;
  history?: UrlHistory;
  debounce?: number;
  instant?: boolean;
}

interface Written {
  pathname: string;
  fromKey: string;
  from: string;
  to: string;
}

let written: Written | null = null;

const bare = (search: string) => (search.startsWith('?') ? search.slice(1) : search);

function aheadOf(location: Location): Written | null {
  const w = written;
  if (!w || w.pathname !== location.pathname || w.fromKey !== location.key || w.from !== bare(location.search)) return null;
  return w;
}

export function writeUrlParams(
  location: Location,
  navigate: NavigateFunction,
  changes: Record<string, string | null>,
  history: UrlHistory,
) {
  const ahead = aheadOf(location);
  const base = ahead ? ahead.to : bare(location.search);
  const params = new URLSearchParams(base);
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === '') params.delete(key);
    else params.set(key, value);
  }
  const search = params.toString();
  if (search === base) return;
  written = ahead
    ? { ...ahead, to: search }
    : { pathname: location.pathname, fromKey: location.key, from: bare(location.search), to: search };
  navigate(
    { pathname: location.pathname, search: search ? `?${search}` : '', hash: location.hash },
    { replace: ahead ? true : history === 'replace' },
  );
}

const identity = (raw: string) => raw as unknown;

export function oneOf<T extends string>(values: readonly T[]): (raw: string) => T | undefined {
  return (raw) => (values.includes(raw as T) ? (raw as T) : undefined);
}

export function useUrlState<T = string>(
  key: string,
  options: UrlStateOptions<T>,
): [T, (next: T, mode?: UrlHistory) => void] {
  const location = useLocation();
  const navigate = useNavigate();
  const { default: fallback, history = 'push', debounce, instant } = options;
  const parse = (options.parse ?? identity) as (raw: string) => T | undefined;
  const serialize = options.serialize ?? ((v: T) => (v === null || v === undefined ? '' : String(v)));

  if (written && written.pathname === location.pathname && written.to === bare(location.search)) written = null;

  const raw = new URLSearchParams(location.search).get(key);
  const parsed = raw === null || raw === '' ? undefined : parse(raw);
  const urlValue = parsed === undefined ? fallback : parsed;

  const [draft, setDraft] = useState<{ value: T } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef({ location, navigate, serialize, fallback });
  latest.current = { location, navigate, serialize, fallback };

  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (timer.current === undefined) setDraft(null);
  }, [raw]);

  const commit = useCallback(
    (next: T, mode: UrlHistory) => {
      const { location: loc, navigate: nav, serialize: ser, fallback: def } = latest.current;
      const text = ser(next);
      writeUrlParams(loc, nav, { [key]: text === ser(def) ? null : text }, mode);
    },
    [key],
  );

  const set = useCallback(
    (next: T, mode?: UrlHistory) => {
      if (!debounce) {
        if (instant) setDraft({ value: next });
        commit(next, mode ?? history);
        return;
      }
      setDraft({ value: next });
      clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        timer.current = undefined;
        commit(next, 'replace');
      }, debounce);
    },
    [commit, debounce, history, instant],
  );

  return [draft ? draft.value : urlValue, set];
}
