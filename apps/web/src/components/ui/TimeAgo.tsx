import { timeAgo } from '@/lib/format';
import { useNow } from '@/lib/useNow';

export function TimeAgo({ iso }: { iso: string }) {
  const now = useNow(true, 15_000);
  return <>{timeAgo(iso, now)}</>;
}
