import { LogoMark, Wordmark } from '@/components/ui/Logo';
import { Suspense, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useApi } from '@/lib/api';
import { useMe, useNotifications, useVersion } from '@/features/hooks';
import { useSession } from '@/store/session';
import { toggleTheme } from '@/lib/theme';
import { runBeforeSignOut } from '@/lib/beforeSignOut';
import { CommandPalette } from './CommandPalette';
import { ConsoleHeader } from './ConsoleHeader';
import { MobileNav } from './MobileNav';
import { MobileDrawer } from './MobileDrawer';
import { NotificationsBell } from './NotificationsBell';
import { RecentRuns } from './RecentRuns';
import { PullToRefresh } from './PullToRefresh';
import { LiveUpdatesNotice } from '@/components/ui/LiveUpdatesNotice';
import { SIDEBAR_GROUPS } from './nav';
import { Icon } from '@/components/ui/Icon';

const TITLES: Record<string, [string, string]> = {
  '/overview': ['Overview', '· all engagements'],
  '/sessions': ['Sessions', '· engagements'],
  '/new': ['New session', ''],
  '/findings': ['Findings', '· triage'],
  '/reports': ['Reports', '· export & hand off'],
  '/servers': ['Servers', '· execution hosts'],
  '/proxies': ['Proxies', '· egress'],
  '/vpn': ['VPN', ''],
  '/settings': ['Settings', ''],
  '/knowledge': ['Knowledge', '· engagement memory'],
  '/playbooks': ['Playbooks', ''],
  '/notifications': ['Notifications', '· activity'],
  '/updates': ['Updates', '· releases'],
};

function useOutside<T extends HTMLElement = HTMLElement>(onClose: () => void) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, [onClose]);
  return ref;
}

export function DashboardShell() {
  const api = useApi();
  const qc = useQueryClient();
  const signOut = useSession((s) => s.signOut);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { data: version } = useVersion();
  const { data: me } = useMe();
  const { data: notifFeed } = useNotifications();
  const notifUnread = notifFeed?.unread ?? 0;

  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem('rc-sidebar') === 'collapsed';
    } catch {
      return false;
    }
  });
  const [palette, setPalette] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [menu, setMenu] = useState<'user' | null>(null);
  const [, force] = useState(0);
  const userRef = useOutside<HTMLSpanElement>(() => setMenu((m) => (m === 'user' ? null : m)));
  const userBtnRef = useRef<HTMLButtonElement>(null);
  const userMenuRef = useRef<HTMLDivElement>(null);

  const menuItems = () =>
    Array.from(userMenuRef.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []);
  const closeMenu = () => {
    setMenu(null);
    userBtnRef.current?.focus();
  };

  useEffect(() => {
    try {
      localStorage.setItem('rc-sidebar', collapsed ? 'collapsed' : 'expanded');
    } catch {
      // ignore
    }
  }, [collapsed]);

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPalette(true);
      }
    };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, []);

  useEffect(() => {
    if (!menu) return;
    userMenuRef.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus();
    const h = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      setMenu(null);
      userBtnRef.current?.focus();
    };
    document.addEventListener('keydown', h);
    return () => document.removeEventListener('keydown', h);
  }, [menu]);

  const onSignOut = async () => {
    await runBeforeSignOut();
    await api.auth.logout().catch(() => undefined);
    signOut();
    qc.clear();
    navigate('/overview');
  };
  const flipTheme = () => {
    toggleTheme();
    force((n) => n + 1);
    setMenu(null);
  };
  const onMenuKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Tab') {
      setMenu(null);
      return;
    }
    const list = menuItems();
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    const next = {
      ArrowDown: (i + 1) % list.length,
      ArrowUp: (Math.max(i, 0) - 1 + list.length) % list.length,
      Home: 0,
      End: list.length - 1,
    }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    list[next]?.focus();
  };

  const consoleMatch = pathname.match(/^\/sessions\/([^/]+)$/);
  const consoleId = consoleMatch && consoleMatch[1] !== 'new' ? consoleMatch[1] : null;
  const fallbackTitle: [string, string] = pathname.startsWith('/servers/')
    ? ['Server', '· execution host']
    : pathname.startsWith('/proxies/')
      ? ['Proxy', '· egress']
      : pathname.startsWith('/vpn/')
        ? ['VPN profile', '']
        : ['REDCELL', ''];
  const [title, sub] = TITLES[pathname] ?? fallbackTitle;
  const showNew = pathname === '/overview' || pathname === '/sessions';

  return (
    <div className={`app-shell${collapsed ? ' collapsed' : ''}`}>
      <aside className="side" inert={collapsed}>
        <div className="ws">
          <LogoMark size={20} className="logo" />
          <Wordmark height={11} className="nm" />
          {version?.current ? (
            <span className="ver">{version.current === 'dev' ? 'dev' : `v${version.current}`}</span>
          ) : null}
          {version?.updateAvailable ? (
            <button type="button" className="upd-badge"
              onClick={() => navigate('/updates')}
              data-tip={`Update available: ${version.latest}`}
            >
              Update
            </button>
          ) : null}
        </div>
        <button type="button" className="search" onClick={() => setPalette(true)}>
          <Icon name="search" />
          Search
          <span className="kbd">⌘K</span>
        </button>
        <div className="side-scroll">
          {SIDEBAR_GROUPS.map((g, i) => (
            <div key={g.label ?? i} className="nav">
              {g.label && <div className="sec-h">{g.label}</div>}
              {g.items.map((n) => (
                <NavLink
                  key={n.to}
                  to={n.to}
                  end={n.end}
                  className={({ isActive }) => `ni${isActive ? ' on' : ''}`}
                >
                  {n.icon}
                  {n.label}
                </NavLink>
              ))}
            </div>
          ))}
          <RecentRuns consoleSessionId={consoleId ?? null} />
        </div>
        <div className="side-foot">
          <span className="menu-wrap" style={{ flex: 1, minWidth: 0 }} ref={userRef}>
            <button type="button" className="userbtn"
              ref={userBtnRef}
              onClick={() => setMenu((m) => (m === 'user' ? null : 'user'))}
              aria-haspopup="menu"
              aria-expanded={menu === 'user'}
              onKeyDown={(e) => {
                if (e.key !== 'ArrowDown' || menu) return;
                e.preventDefault();
                setMenu('user');
              }}
            >
              <span className="avatar" />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="u">{me?.username ?? 'Account'}</div>
                <div className="e">{me?.role ?? ''}</div>
              </div>
              <Icon name="chevronUp" className="caret" />
            </button>
            <div
              ref={userMenuRef}
              className="menu up"
              role="menu"
              aria-label="Account"
              style={{ display: menu === 'user' ? 'block' : 'none', width: '100%' }}
              onKeyDown={onMenuKey}
            >
              <button
                type="button"
                role="menuitem"
                className="menu-item"
                onClick={() => {
                  closeMenu();
                  navigate('/settings');
                }}
              >
                Settings
                <Icon name="settings" className="mi-ic" />
              </button>
              <button
                type="button"
                role="menuitem"
                className="menu-item"
                onClick={() => {
                  closeMenu();
                  navigate('/notifications');
                }}
              >
                Notifications
                <span className="mi-right">
                  {notifUnread > 0 ? <span className="mi-count">{notifUnread}</span> : null}
                  <Icon name="bell" />
                </span>
              </button>
              <div className="menu-sep" role="separator" />
              <button
                type="button"
                role="menuitem"
                className="menu-item"
                onClick={() => {
                  flipTheme();
                  closeMenu();
                }}
              >
                Toggle theme
              </button>
              <div className="menu-sep" role="separator" />
              <button type="button" role="menuitem" className="menu-item" onClick={onSignOut}>
                Sign out
                <Icon name="logout" className="mi-ic" />
              </button>
            </div>
          </span>
          {collapsed ? null : <NotificationsBell />}
        </div>
      </aside>

      <div className="main-pad">
        <section className="main-card">
        <header className="head">
          <button type="button"
            className="iconbtn side-toggle"
            onClick={() => setCollapsed((v) => !v)}
            data-tip={collapsed ? 'Show sidebar' : 'Hide sidebar'}
            aria-label={collapsed ? 'Show sidebar' : 'Hide sidebar'}
          >
            <Icon name="sidebar" />
          </button>
          {consoleId ? (
            <ConsoleHeader sessionId={consoleId} />
          ) : (
            <>
              <h1>{title}</h1>
              {sub && <span className="sub">{sub}</span>}
              <div className="grow" />
              {showNew && (
                <button type="button" className="btn pri" aria-label="New session" onClick={() => navigate('/new')}>
                  <Icon name="plus" />
                  <span className="btn-lbl">New session</span>
                </button>
              )}
            </>
          )}
          <button
            type="button"
            className="iconbtn head-search"
            onClick={() => setPalette(true)}
            data-tip="Search"
            aria-label="Search"
          >
            <Icon name="search" />
          </button>
          {collapsed ? (
            <span className="mobile-hide">
              <NotificationsBell below />
            </span>
          ) : null}
          <button
            type="button"
            className={`iconbtn${consoleId ? ' mobile-hide' : ''}`}
            onClick={flipTheme}
            data-tip="Toggle theme"
            aria-label="Toggle theme"
          >
            <Icon name="theme" />
          </button>
        </header>
        <LiveUpdatesNotice />
        {consoleId ? (
          <div className="console-body">
            <Suspense fallback={<div className="route-loading" />}>
              <Outlet />
            </Suspense>
          </div>
        ) : (
          <PullToRefresh className="body-normal">
            <Suspense fallback={<div className="route-loading" />}>
              <Outlet />
            </Suspense>
          </PullToRefresh>
        )}
        </section>
      </div>

      <MobileNav onMore={() => setDrawer(true)} />
      <MobileDrawer
        open={drawer}
        onClose={() => setDrawer(false)}
        version={version}
        unread={notifUnread}
        onUpdate={() => navigate('/updates')}
        onToggleTheme={flipTheme}
        onSignOut={onSignOut}
      />

      {palette ? <CommandPalette open onClose={() => setPalette(false)} /> : null}
    </div>
  );
}
