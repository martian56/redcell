import { useEffect, useRef } from 'react';
import { usePendingApprovalCount, useSession } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { PANEL_LABELS, SWAPPABLE, panelsFor, type PanelId } from '@/store/workspace';
import { useUrlState } from '@/lib/urlState';
import { PanelView } from './panels/PanelView';

const panelParam = (raw: string) => (SWAPPABLE.includes(raw as PanelId) ? (raw as PanelId) : undefined);

export function defaultMobilePanel(tabs: PanelId[]): PanelId {
  return tabs.includes('chat') ? 'chat' : (tabs[0] ?? 'chat');
}

export function mobileTabOrder(tabs: PanelId[]): PanelId[] {
  return tabs.includes('chat') ? ['chat', ...tabs.filter((p) => p !== 'chat')] : tabs;
}

export function MobileWorkspace() {
  const sessionId = useUI((s) => s.activeSessionId);
  const { data: session } = useSession(sessionId);
  const planning = session?.status === 'planning';
  const pendingApprovals = usePendingApprovalCount(session && !planning ? sessionId : null);
  const allowed = planning ? panelsFor(session) : null;
  const tabs = mobileTabOrder(allowed ? SWAPPABLE.filter((p) => allowed.includes(p)) : SWAPPABLE);
  const [picked, setPicked] = useUrlState<PanelId | null>('tab', {
    default: null,
    parse: panelParam,
    serialize: (v) => v ?? '',
  });
  const active = picked && tabs.includes(picked) ? picked : defaultMobilePanel(tabs);
  const tabKey = tabs.join(",");
  const strip = useRef<HTMLDivElement>(null);
  useEffect(() => {
    strip.current
      ?.querySelector<HTMLElement>('[aria-selected="true"]')
      ?.scrollIntoView?.({ inline: 'nearest', block: 'nearest' });
  }, [active, tabKey]);
  return (
    <div className="mws">
      <div ref={strip} className="mws-tabs" role="tablist" aria-label="Panels">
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
            {p === 'interceptions' && pendingApprovals > 0 ? (
              <span className="ptab-badge" aria-label={`${pendingApprovals} pending approvals`}>
                {pendingApprovals}
              </span>
            ) : null}
          </button>
        ))}
      </div>
      <div className="mws-body">
        <PanelView id={active} />
      </div>
    </div>
  );
}
