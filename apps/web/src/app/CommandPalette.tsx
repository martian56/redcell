import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useProxies, useServers, useSessions, useVpnProfiles } from '@/features/hooks';
import { keepTabInside, useRestoreFocusOnClose } from '@/components/ui/Dialog';
import { Icon, type IconName } from '@/components/ui/Icon';

type Group = 'Actions' | 'Pages' | 'Sessions' | 'Servers' | 'Proxies' | 'VPN';
type IconKey = IconName;

interface Item {
  id: string;
  group: Group;
  label: string;
  sub?: string;
  to: string;
  icon: IconKey;
  keywords?: string;
}

const ACTIONS: Item[] = [
  { id: 'a-new', group: 'Actions', label: 'New session', sub: 'Plan a new engagement in chat', to: '/new', icon: 'plus' },
];

const PAGES: Item[] = [
  { id: 'p-overview', group: 'Pages', label: 'Overview', to: '/overview', icon: 'overview' },
  { id: 'p-sessions', group: 'Pages', label: 'Sessions', to: '/sessions', icon: 'sessions' },
  { id: 'p-findings', group: 'Pages', label: 'Findings', to: '/findings', icon: 'findings' },
  { id: 'p-reports', group: 'Pages', label: 'Reports', to: '/reports', icon: 'reports' },
  { id: 'p-servers', group: 'Pages', label: 'Servers', to: '/servers', icon: 'servers' },
  { id: 'p-proxies', group: 'Pages', label: 'Proxies', to: '/proxies', icon: 'proxies' },
  { id: 'p-vpn', group: 'Pages', label: 'VPN', to: '/vpn', icon: 'vpn', keywords: 'openvpn wireguard hackthebox tryhackme' },
  { id: 'p-knowledge', group: 'Pages', label: 'Knowledge', to: '/knowledge', icon: 'knowledge', keywords: 'memory engagement' },
  { id: 'p-playbooks', group: 'Pages', label: 'Playbooks', to: '/playbooks', icon: 'playbooks', keywords: 'skills techniques' },
  { id: 'p-notifications', group: 'Pages', label: 'Notifications', to: '/notifications', icon: 'bell', keywords: 'alerts unread' },
  { id: 'p-settings', group: 'Pages', label: 'Settings', to: '/settings', icon: 'settings' },
  { id: 'p-updates', group: 'Pages', label: 'Updates', to: '/updates', icon: 'updates', keywords: 'version release upgrade changelog' },
];

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  return open ? <CommandPalettePanel onClose={onClose} /> : null;
}

function CommandPalettePanel({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const { data: sessions } = useSessions();
  const { data: servers } = useServers();
  const { data: proxies } = useProxies();
  const { data: vpnProfiles } = useVpnProfiles();
  const [q, setQ] = useState('');
  const [active, setActive] = useState(0);
  const listId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  useRestoreFocusOnClose(panelRef);

  const entities = useMemo<Item[]>(
    () => [
      ...(sessions ?? []).map((s) => ({
        id: `s-${s.id}`, group: 'Sessions' as const, label: s.name, sub: s.client,
        to: `/sessions/${s.id}`, icon: 'sessions' as const,
        keywords: [s.client, ...(s.targets ?? [])].join(' '),
      })),
      ...(servers ?? []).map((s) => ({
        id: `sv-${s.id}`, group: 'Servers' as const, label: s.name, sub: s.host,
        to: `/servers/${s.id}`, icon: 'server' as const, keywords: s.host,
      })),
      ...(proxies ?? []).map((p) => ({
        id: `px-${p.id}`, group: 'Proxies' as const, label: p.label, sub: p.url,
        to: `/proxies/${p.id}`, icon: 'proxy' as const, keywords: p.url,
      })),
      ...(vpnProfiles ?? []).map((v) => ({
        id: `vpn-${v.id}`, group: 'VPN' as const, label: v.name, sub: v.summary.remoteHost ?? v.kind,
        to: `/vpn/${v.id}`, icon: 'vpn' as const, keywords: `${v.kind} ${v.summary.remoteHost ?? ''}`,
      })),
    ],
    [sessions, servers, proxies, vpnProfiles],
  );

  const items = useMemo(() => {
    const query = q.trim().toLowerCase();
    if (!query) return [...ACTIONS, ...PAGES];
    const hit = (it: Item) => `${it.label} ${it.sub ?? ''} ${it.keywords ?? ''}`.toLowerCase().includes(query);
    return [...ACTIONS, ...PAGES, ...entities].filter(hit).slice(0, 50);
  }, [q, entities]);

  const safeActive = items.length > 0 ? Math.min(active, items.length - 1) : -1;
  const activeOptionId = safeActive >= 0 ? `${listId}-opt-${safeActive}` : undefined;

  const groups = useMemo(() => {
    const out: { group: Group; rows: { item: Item; index: number }[] }[] = [];
    items.forEach((item, index) => {
      const last = out[out.length - 1];
      if (last && last.group === item.group) last.rows.push({ item, index });
      else out.push({ group: item.group, rows: [{ item, index }] });
    });
    return out;
  }, [items]);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => setActive(0), [q]);

  useEffect(() => {
    if (safeActive < 0) return;
    const row = listRef.current?.querySelector<HTMLElement>(`[data-index="${safeActive}"]`);
    row?.scrollIntoView?.({ block: 'nearest' });
  }, [safeActive, q]);

  const choose = (it?: Item) => {
    const target = it ?? (safeActive >= 0 ? items[safeActive] : undefined) ?? items[0];
    if (target) {
      navigate(target.to);
      onClose();
    }
  };

  return (
    <div
      className="overlay on"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) {
          e.preventDefault();
          onClose();
        }
      }}
    >
      <div
        ref={panelRef}
        className="modal palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        tabIndex={-1}
        onKeyDown={keepTabInside}
      >
        <div className="palette-in">
          <Icon name="search" />
          <input
            ref={inputRef}
            role="combobox"
            aria-label="Search sessions, servers, proxies, or go to a page"
            aria-autocomplete="list"
            aria-expanded={items.length > 0}
            aria-controls={listId}
            aria-activedescendant={activeOptionId}
            value={q}
            placeholder="Search sessions, servers, proxies, or go to a page…"
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') choose();
              else if (e.key === 'Escape') onClose();
              else if (e.key === 'ArrowDown') {
                e.preventDefault();
                setActive((a) => (a + 1) % Math.max(items.length, 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setActive((a) => (a - 1 + items.length) % Math.max(items.length, 1));
              }
            }}
          />
        </div>
        <div ref={listRef} id={listId} role="listbox" aria-label="Search results" className="palette-list">
          {items.length === 0 ? (
            <div className="meta" style={{ padding: '14px' }}>
              No matches.
            </div>
          ) : (
            groups.map((g) => (
              <div key={g.group} role="group" aria-labelledby={`${listId}-grp-${g.group}`}>
                <div id={`${listId}-grp-${g.group}`} className="palette-group">
                  {g.group}
                </div>
                {g.rows.map(({ item: c, index }) => (
                  <button
                    key={c.id}
                    id={`${listId}-opt-${index}`}
                    type="button"
                    role="option"
                    aria-selected={index === safeActive}
                    data-index={index}
                    className={`palette-item${index === safeActive ? ' act' : ''}`}
                    onMouseEnter={() => setActive(index)}
                    onClick={() => choose(c)}
                  >
                    <Icon name={c.icon} />
                    <span className="txt">
                      <span className="lbl">{c.label}</span>
                      {c.sub ? <span className="sub">{c.sub}</span> : null}
                    </span>
                  </button>
                ))}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
