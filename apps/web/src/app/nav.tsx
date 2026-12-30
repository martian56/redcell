import type { ReactElement } from 'react';
import { Icon } from '@/components/ui/Icon';

export interface NavItem {
  to: string;
  label: string;
  icon: ReactElement;
  end?: boolean;
}

export const NAV_ICONS = {
  overview: <Icon name="overview" />,
  sessions: <Icon name="sessions" />,
  servers: <Icon name="servers" />,
  proxies: <Icon name="proxies" />,
  vpn: <Icon name="vpn" />,
  settings: <Icon name="settings" />,
  updates: <Icon name="updates" />,
  findings: <Icon name="findings" />,
  reports: <Icon name="reports" />,
  knowledge: <Icon name="knowledge" />,
  playbooks: <Icon name="playbooks" />,
  notifications: <Icon name="bell" />,
  more: <Icon name="more" />,
};

export const PRIMARY_NAV: NavItem[] = [
  { to: '/overview', label: 'Overview', icon: NAV_ICONS.overview },
  { to: '/sessions', label: 'Sessions', icon: NAV_ICONS.sessions, end: true },
  { to: '/findings', label: 'Findings', icon: NAV_ICONS.findings },
  { to: '/reports', label: 'Reports', icon: NAV_ICONS.reports },
  { to: '/knowledge', label: 'Knowledge', icon: NAV_ICONS.knowledge },
];

export const PLAYBOOKS_NAV: NavItem = { to: '/playbooks', label: 'Playbooks', icon: NAV_ICONS.playbooks };

export const NOTIFICATIONS_NAV: NavItem = { to: '/notifications', label: 'Notifications', icon: NAV_ICONS.notifications };

export const DRAWER_NAV: NavItem[] = [PLAYBOOKS_NAV, NOTIFICATIONS_NAV];

export const SECONDARY_NAV: NavItem[] = [
  { to: '/servers', label: 'Servers', icon: NAV_ICONS.servers },
  { to: '/proxies', label: 'Proxies', icon: NAV_ICONS.proxies },
  { to: '/vpn', label: 'VPN', icon: NAV_ICONS.vpn },
  { to: '/settings', label: 'Settings', icon: NAV_ICONS.settings },
  { to: '/updates', label: 'Updates', icon: NAV_ICONS.updates },
];

export const SIDEBAR_GROUPS: { label?: string; items: NavItem[] }[] = [
  { items: [...PRIMARY_NAV, PLAYBOOKS_NAV] },
  { label: 'Infrastructure', items: SECONDARY_NAV },
];
