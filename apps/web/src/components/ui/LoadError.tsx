import { useState } from 'react';
import { Button } from './primitives';

interface Loadable {
  data: unknown;
  errorUpdateCount: number;
  refetch: () => Promise<unknown>;
}

export function loadFailed(query: Loadable): boolean {
  return query.data === undefined && query.errorUpdateCount > 0;
}

export function LoadError({ what, onRetry }: { what: string; onRetry: () => Promise<unknown> | void }) {
  const [busy, setBusy] = useState(false);
  const retry = async () => {
    setBusy(true);
    try {
      await onRetry();
    } finally {
      setBusy(false);
    }
  };
  return (
    <div role="alert" className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
      <p className="m-0 font-mono text-xs text-faint">Could not load {what}.</p>
      <Button disabled={busy} onClick={() => void retry()}>
        Try again
      </Button>
    </div>
  );
}
