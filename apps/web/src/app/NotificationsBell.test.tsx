import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const markRead = vi.fn();
const markAll = vi.fn();

vi.mock('@/features/hooks', () => ({
  useNotifications: () => ({
    data: {
      items: [
        {
          id: 'n1',
          kind: 'run_failed',
          title: 'Run failed',
          body: 'Globex run stopped.',
          link: 'sessions/s1',
          read: false,
          createdAt: new Date().toISOString(),
        },
      ],
      unread: 1,
    },
  }),
  useMarkNotificationRead: () => ({ mutate: markRead }),
  useMarkAllNotificationsRead: () => ({ mutate: markAll }),
}));

import { NotificationsBell } from './NotificationsBell';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('NotificationsBell', () => {
  it.each([
    ['below the header', true, 10, 40, 306],
    ['above the sidebar button', false, 320, 350, 306],
  ])('fits the panel in a short window when it opens %s', (_where, below, top, bottom, room) => {
    vi.stubGlobal('innerHeight', 360);
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ left: 20, top, bottom } as DOMRect);
    render(
      <MemoryRouter>
        <NotificationsBell below={below} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: /unread notifications/i }));
    expect(screen.getByRole('dialog', { name: 'Notifications' })).toHaveStyle({ maxHeight: `${room}px` });
  });

  it('opens the panel and lists notifications', () => {
    render(
      <MemoryRouter>
        <NotificationsBell />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: /unread notifications/i }));
    expect(screen.getByText('Run failed')).toBeInTheDocument();
    expect(screen.getByText('Globex run stopped.')).toBeInTheDocument();
  });

  it('marks all read from the panel', () => {
    render(
      <MemoryRouter>
        <NotificationsBell />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: /unread notifications/i }));
    fireEvent.click(screen.getByText('Mark all read'));
    expect(markAll).toHaveBeenCalled();
  });

  it('moves focus into the popup on open and returns it to the bell on Escape', () => {
    render(
      <MemoryRouter>
        <NotificationsBell />
      </MemoryRouter>,
    );
    const bell = screen.getByRole('button', { name: /unread notifications/i });
    bell.focus();
    fireEvent.click(bell);

    const dialog = screen.getByRole('dialog', { name: 'Notifications' });
    expect(dialog.contains(document.activeElement)).toBe(true);

    const markAllBtn = screen.getByRole('button', { name: 'Mark all read' });
    markAllBtn.focus();
    expect(document.activeElement).toBe(markAllBtn);

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Notifications' })).toBeNull();
    expect(document.activeElement).toBe(bell);
  });
});
