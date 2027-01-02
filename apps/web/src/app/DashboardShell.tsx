import { LogoMark, Wordmark } from '@/components/ui/Logo';
import { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useApi } from '@/lib/api';
import { useMe, useNotifications, useSession as useSessionData, useVersion } from '@/features/hooks';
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
    const h = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenu(null);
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

  const consoleMatch = pathname.match(/^\/sessions\/([^/]+)$/);
  const consoleId = consoleMatch && consoleMatch[1] && consoleMatch[1] !== 'new' ? consoleMatch[1] : null;
  const { data: consoleSession } = useSessionData(consoleId);
  const [waitingTitle, setWaitingTitle] = useState<{ sessionId: string; title: string } | null>(null);
  const setConsoleWaitingTitle = useCallback(
    (next: string | null) => {
      setWaitingTitle(consoleId && next ? { sessionId: consoleId, title: next } : null);
    },
    [consoleId],
  );
  const fallbackTitle: [string, string] = pathname.startsWith('/servers/')
    ? ['Server', '· execution host']
    : pathname.startsWith('/proxies/')
      ? ['Proxy', '· egress']
      : pathname.startsWith('/vpn/')
        ? ['VPN profile', '']
        : ['REDCELL', ''];
  const [title, sub] = TITLES[pathname] ?? fallbackTitle;
  const consoleSessionName = consoleSession?.name?.trim();
  const pageTitle = consoleId
    ? `${consoleSessionName || 'Session'} - REDCELL`
    : title === 'REDCELL'
      ? 'REDCELL'
      : `${title} - REDCELL`;
  const activeWaitingTitle = consoleId && waitingTitle?.sessionId === consoleId ? waitingTitle.title : null;
  const showNew = pathname === '/overview' || pathname === '/sessions';

  useEffect(() => {
    document.title = activeWaitingTitle ?? pageTitle;
  }, [activeWaitingTitle, pageTitle]);

  useEffect(() => {
    return () => {
      document.title = 'REDCELL';
    };
  }, []);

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
              onClick={() => setMenu((m) => (m === 'user' ? null : 'user'))}
              aria-haspopup="menu"
              aria-expanded={menu === 'user'}
            >
              <span className="avatar" />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="u">{me?.username ?? 'Account'}</div>
                <div className="e">{me?.role ?? ''}</div>
              </div>
              <Icon name="chevronUp" className="caret" />
            </button>
            <div className="menu up" role="menu" style={{ display: menu === 'user' ? 'block' : 'none', width: '100%' }}>
              <button
                type="button"
                className="menu-item"
                onClick={() => {
                  setMenu(null);
                  navigate('/settings');
                }}
              >
                Settings
                <Icon name="settings" className="mi-ic" />
              </button>
              <button
                type="button"
                className="menu-item"
                onClick={() => {
                  setMenu(null);
                  navigate('/notifications');
                }}
              >
                Notifications
                <span className="mi-right">
                  {notifUnread > 0 ? <span className="mi-count">{notifUnread}</span> : null}
                  <Icon name="bell" />
                </span>
              </button>
              <div className="menu-sep" />
              <button type="button" className="menu-item" onClick={flipTheme}>
                Toggle theme
              </button>
              <div className="menu-sep" />
              <button type="button" className="menu-item" onClick={onSignOut}>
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
            <ConsoleHeader sessionId={consoleId} onWaitingTitleChange={setConsoleWaitingTitle} />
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
