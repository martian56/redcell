import { useCallback } from 'react';
import { useStartSession } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';

export function useStartRun(sessionId: string | null) {
  const start = useStartSession();
  const setActiveRun = useUI((s) => s.setActiveRun);
  const { mutateAsync } = start;
  const run = useCallback(async () => {
    if (!sessionId) return false;
    try {
      const out = await mutateAsync(sessionId);
      setActiveRun(out.run.id);
      return true;
    } catch (err) {
      toast(errorDetail(err) ?? 'The run could not start.', 'error');
      return false;
    }
  }, [sessionId, mutateAsync, setActiveRun]);
  return { start: run, pending: start.isPending };
}
