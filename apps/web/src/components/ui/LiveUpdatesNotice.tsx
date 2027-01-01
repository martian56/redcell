import { useEffect, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useApi } from '@/lib/api';
import { useLiveUpdatesHealth } from '@/features/hooks';

export function LiveUpdatesNotice() {
  const api = useApi();
  const qc = useQueryClient();
  const { data } = useLiveUpdatesHealth();
  const redisState = data?.checks.redis;
  const degraded = redisState === 'down';
  const wasDegraded = useRef(false);

  useEffect(() => {
    if (redisState === 'down') {
      wasDegraded.current = true;
    } else if (redisState === 'ok' && wasDegraded.current) {
      wasDegraded.current = false;
      api.reconnectLive?.();
      void qc.invalidateQueries({ queryKey: ['notifications'] });
    }
  }, [api, qc, redisState]);

  if (!degraded) return null;
  return (
    <div
      role="status"
      className="flex flex-none items-center justify-center gap-2 border-b border-border px-3 py-1.5 text-center text-[12px]"
      style={{ color: 'var(--med)', background: 'color-mix(in srgb, var(--med) 10%, transparent)' }}
    >
      <span className="hd warn flex-none" aria-hidden="true" />
      Live updates are degraded. Redis is unreachable, so new events may not appear until it recovers.
    </div>
  );
}
