import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import type { Notification, NotificationKind } from '@redcell/api-client';
import {
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotifications,
} from '@/features/hooks';
import { requestLeave } from '@/lib/leaveGuard';
import { TimeAgo } from '@/components/ui/TimeAgo';
import { Icon } from '@/components/ui/Icon';

const WIDTH = 320;
const GAP = 6;
const MARGIN = 8;

function KindIcon({ kind }: { kind: NotificationKind }) {
  switch (kind) {
    case 'run_completed':
      return (
        <Icon name="check" />
      );
    case 'run_failed':
      return (
        <Icon name="alert" />
      );
    case 'finding':
      return (
        <Icon name="findings" />
      );
    case 'report_ready':
      return (
        <Icon name="reports" />
      );
    case 'operator_question':
    case 'operator_approval':
      return (
        <Icon name="user" />
      );
    case 'update_available':
      return <Icon name="updates" />;
    default:
      return (
        <Icon name="servers" />
      );
  }
}

export function NotificationRow({
  n,
  onOpen,
}: {
  n: Notification;
  onOpen: (n: Notification) => void;
}) {
  return (
    <button
      type="button"
      className={`ntf-item${n.read ? '' : ' unread'}`}
      onClick={() => onOpen(n)}
    >
      <span className={`ntf-ic ${n.kind}`}>
        <KindIcon kind={n.kind} />
      </span>
      <span className="ntf-b">
        <span className="ntf-it-title">{n.title}</span>
        {n.body ? <span className="ntf-it-sub">{n.body}</span> : null}
        <span className="ntf-it-time"><TimeAgo iso={n.createdAt} /></span>
      </span>
      {!n.read ? <span className="ntf-unread" /> : null}
    </button>
  );
}

export function NotificationsBell({ below = false }: { below?: boolean }) {
  const { data: feed } = useNotifications();
  const markRead = useMarkNotificationRead();
  const markAll = useMarkAllNotificationsRead();
  const navigate = useNavigate();

  const unread = feed?.unread ?? 0;
  const items = feed?.items ?? [];

  const wrapRef = useRef<HTMLDivElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top?: number; bottom?: number; maxHeight: number } | null>(null);
  const open = pos !== null;

  const place = useCallback(() => {
    const el = wrapRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const left = Math.max(MARGIN, Math.min(r.left, window.innerWidth - WIDTH - MARGIN));
    const room = (below ? window.innerHeight - r.bottom : r.top) - GAP - MARGIN;
    setPos(
      below
        ? { left, top: r.bottom + GAP, maxHeight: room }
        : { left, bottom: window.innerHeight - r.top + GAP, maxHeight: room },
    );
  }, [below]);
  const close = useCallback(() => setPos(null), []);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (wrapRef.current?.contains(t) || popRef.current?.contains(t)) return;
      close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close();
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', close);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', close);
    };
  }, [open, close]);

  const openItem = (id: string, link?: string) => {
    markRead.mutate(id);
    close();
    if (link) {
      const to = `/${link}`;
      requestLeave(to, () => navigate(to));
    }
  };

  return (
    <div ref={wrapRef} className="ntf-wrap">
      <button
        type="button"
        className={`ntf-btn${open ? ' on' : ''}`}
        aria-label={unread ? `${unread} unread notifications` : 'Notifications'}
        aria-haspopup="dialog"
        aria-expanded={open}
        data-tip={unread ? `${unread} unread` : 'Notifications'}
        onClick={() => (open ? close() : place())}
      >
        <Icon name="bell" />
        {unread > 0 ? <span className="ntf-dot" /> : null}
      </button>
      {open && pos
        ? createPortal(
            <div
              ref={popRef}
              role="dialog"
              aria-label="Notifications"
              className="ntf-panel"
              style={{ position: 'fixed', ...pos, width: WIDTH }}
            >
              <div className="ntf-head">
                <span className="ntf-title">Notifications</span>
                <button
                  type="button"
                  className="ntf-all"
                  disabled={unread === 0}
                  onClick={() => markAll.mutate()}
                >
                  Mark all read
                </button>
              </div>
              <div className="ntf-list">
                {items.length === 0 ? (
                  <div className="ntf-empty">Nothing yet. Runs, findings and reports show up here.</div>
                ) : (
                  items.slice(0, 12).map((n) => (
                    <NotificationRow key={n.id} n={n} onOpen={(x) => openItem(x.id, x.link)} />
                  ))
                )}
              </div>
              <button
                type="button"
                className="ntf-foot"
                onClick={() => {
                  close();
                  requestLeave('/notifications', () => navigate('/notifications'));
                }}
              >
                See all notifications
              </button>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
