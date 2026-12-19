import { useState } from 'react';
import { useSession } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { PANEL_LABELS, SWAPPABLE, panelsFor, type PanelId } from '@/store/workspace';
import { useUrlState } from '@/lib/urlState';
import { PanelView } from './panels/PanelView';

const panelParam = (raw: string) => (SWAPPABLE.includes(raw as PanelId) ? (raw as PanelId) : undefined);

export function MobileWorkspace() {
  const sessionId = useUI((s) => s.activeSessionId);
  const { data: session } = useSession(sessionId);
  const planning = session?.status === 'planning';
  const allowed = planning ? panelsFor(session) : null;
  const tabs = allowed ? SWAPPABLE.filter((p) => allowed.includes(p)) : SWAPPABLE;
  const [picked, setPicked] = useUrlState<PanelId | null>('tab', {
    default: null,
    parse: panelParam,
    serialize: (v) => v ?? '',
  });
  const [planned, setPlanned] = useState(false);
  if (planning && !planned) setPlanned(true);
  const active = picked && tabs.includes(picked) ? picked : planning || planned ? 'chat' : 'agents';
  return (
    <div className="mws">
      <div className="mws-tabs" role="tablist" aria-label="Panels">
        {tabs.map((p) => (
          <button
            key={p}
            type="button"
            role="tab"
            aria-selected={p === active}
            className={`mws-tab${p === active ? ' on' : ''}`}
            onClick={() => setPicked(p)}
          >
            {PANEL_LABELS[p]}
          </button>
        ))}
      </div>
      <div className="mws-body">
        <PanelView id={active} />
      </div>
    </div>
  );
}
