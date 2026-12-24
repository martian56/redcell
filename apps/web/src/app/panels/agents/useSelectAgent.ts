import { useCallback } from 'react';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';

export function useSelectAgent(): { selectedId: string | null; selectAgent: (id: string) => void } {
  const selection = useUI((s) => s.selection);
  const select = useUI((s) => s.select);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const selectAgent = useCallback(
    (id: string) => {
      select({ type: 'agent', id });
      revealPanel('context');
    },
    [select, revealPanel],
  );
  return { selectedId: selection?.type === 'agent' ? selection.id : null, selectAgent };
}
