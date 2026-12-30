import { useLinkDown } from '@/lib/liveLink';
import { Spinner } from './primitives';

export function Reconnecting({ link }: { link: string }) {
  if (!useLinkDown(link)) return null;
  return (
    <div role="status" className="flex flex-none items-center justify-center gap-2 px-3 py-1.5 text-[12px] text-faint">
      <Spinner className="h-3 w-3" />
      Connection lost. Reconnecting...
    </div>
  );
}
