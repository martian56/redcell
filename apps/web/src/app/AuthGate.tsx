import { useEffect, useState, type ReactNode } from 'react';
import { useApi } from '@/lib/api';
import { loginErrorMessage } from '@/lib/errors';
import { useSession } from '@/store/session';
import { Button, Spinner } from '@/components/ui/primitives';
import { LogoMark, Wordmark } from '@/components/ui/Logo';

export function isSessionRejected(err: unknown): boolean {
  const status = (err as { status?: unknown } | null)?.status;
  return status === 401 || status === 403;
}

export function retryDelayMs(attempt: number): number {
  return Math.min(1000 * 2 ** attempt, 8000);
}

export function AuthGate({ children }: { children: ReactNode }) {
  const api = useApi();
  const authed = useSession((s) => s.authed);
  const markAuthed = useSession((s) => s.signIn);
  const signOut = useSession((s) => s.signOut);

  const [checking, setChecking] = useState(true);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);

  // Server cookie is the source of truth: clear a stale client flag so login
  // shows instead of a dashboard that 401s. ?demo=1 skips this for demos.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get('demo') === '1') {
      markAuthed();
      setChecking(false);
      return;
    }
    if (!useSession.getState().authed) {
      setChecking(false);
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = (attempt: number) => {
      api.auth
        .me()
        .then(() => {
          if (cancelled) return;
          markAuthed();
          setChecking(false);
        })
        .catch((err: unknown) => {
          if (cancelled) return;
          if (isSessionRejected(err)) {
            signOut();
            setChecking(false);
            return;
          }
          timer = setTimeout(() => check(attempt + 1), retryDelayMs(attempt));
        });
    };
    check(0);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [api, markAuthed, signOut]);

  const signIn = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await api.auth.login(username, password);
      markAuthed();
    } catch (err) {
      setError(loginErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (checking) {
    return (
      <div className="grid h-screen w-screen place-items-center bg-bg">
        <Spinner />
      </div>
    );
  }

  if (authed) return <>{children}</>;

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!busy) void signIn();
  };

  const field =
    'h-11 w-full rounded-[var(--radius)] border border-border2 bg-panel px-3.5 text-[14px] text-text outline-none transition-colors placeholder:text-faint focus:border-accent';

  return (
    <div className="grid min-h-screen w-screen place-items-center bg-bg px-6 text-text">
      <main className="flex w-full max-w-[340px] flex-col items-center">
        <LogoMark size={44} />
        <Wordmark height={15} className="mt-5" />

        <form onSubmit={onSubmit} className="mt-10 flex w-full flex-col gap-3" noValidate>
          <input
            name="username"
            aria-label="Username"
            placeholder="Username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            spellCheck={false}
            autoCapitalize="none"
            className={field}
          />
          <input
            name="password"
            type="password"
            aria-label="Password"
            placeholder="Password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={field}
          />

          {error ? (
            <p role="alert" className="text-[13px] text-crit">
              {error}
            </p>
          ) : null}

          <Button
            type="submit"
            variant="primary"
            className="mt-2 h-11 justify-center text-[14px]"
            disabled={busy}
            aria-busy={busy}
          >
            {busy ? (
              <>
                <Spinner />
                <span className="sr-only">Signing in</span>
              </>
            ) : (
              'Sign in'
            )}
          </Button>
        </form>
      </main>
    </div>
  );
}
