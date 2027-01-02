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

import { NotificationsBell, NotificationRow } from './NotificationsBell';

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

  it('uses the alert icon and failed styling for report_failed notifications', () => {
    const base = {
      title: 'Report failed',
      body: 'Export failed.',
      link: 'sessions/s1',
      read: false,
      createdAt: new Date().toISOString(),
    };
    const { container } = render(
      <>
        <NotificationRow n={{ ...base, id: 'n-report-failed', kind: 'report_failed' }} onOpen={vi.fn()} />
        <NotificationRow n={{ ...base, id: 'n-run-failed', kind: 'run_failed' }} onOpen={vi.fn()} />
        <NotificationRow n={{ ...base, id: 'n-server', kind: 'infra' }} onOpen={vi.fn()} />
      </>,
    );
    const reportIcon = container.querySelector('.ntf-ic.report_failed');
    const runFailedIcon = container.querySelector('.ntf-ic.run_failed');
    const serverIcon = container.querySelector('.ntf-ic.infra');
    expect(reportIcon).not.toBeNull();
    expect(reportIcon?.querySelector('svg')?.innerHTML).toBe(runFailedIcon?.querySelector('svg')?.innerHTML);
    expect(reportIcon?.querySelector('svg')?.innerHTML).not.toBe(serverIcon?.querySelector('svg')?.innerHTML);
  });
});
