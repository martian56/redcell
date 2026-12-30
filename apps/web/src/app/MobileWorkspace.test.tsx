import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactElement } from 'react';
import { MemoryRouter, useLocation } from 'react-router-dom';

const h = vi.hoisted(() => ({
  session: undefined as undefined | { kind: string; status: string },
  pendingApprovals: 0,
}));

vi.mock('./panels/PanelView', () => ({
  PanelView: ({ id }: { id: string }) => <div data-testid="panel">{id}</div>,
}));
vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: h.session }),
  usePendingApprovalCount: () => h.pendingApprovals,
}));

import { MobileWorkspace, defaultMobilePanel, mobileTabOrder } from './MobileWorkspace';

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.search}</div>;
}

function inRouter(ui: ReactElement, url = '/sessions/ses-1') {
  return (
    <MemoryRouter initialEntries={[url]}>
      {ui}
      <Where />
    </MemoryRouter>
  );
}

describe('MobileWorkspace', () => {
  it('opens on the chat panel by default', () => {
    h.session = { kind: 'network', status: 'active' };
    render(inRouter(<MobileWorkspace />));
    expect(screen.getByTestId('panel')).toHaveTextContent('chat');
    expect(screen.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'true');
  });

  it('puts the chat tab first in the strip and scrolls the active tab into view', () => {
    h.session = { kind: 'network', status: 'active' };
    const seen: string[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      seen.push(this.textContent ?? '');
    };
    try {
      render(inRouter(<MobileWorkspace />, '/sessions/ses-1?tab=findings'));
      expect(screen.getAllByRole('tab')[0]).toHaveTextContent('Chat');
      expect(seen).toContain('Findings');
      fireEvent.click(screen.getByRole('tab', { name: 'Chat' }));
      expect(seen.at(-1)).toBe('Chat');
    } finally {
      Element.prototype.scrollIntoView = original;
    }
    expect(mobileTabOrder(['agents', 'feed'])).toEqual(['agents', 'feed']);
  });

  it('lets a panel named in the URL win over the chat default', () => {
    h.session = { kind: 'network', status: 'active' };
    render(inRouter(<MobileWorkspace />, '/sessions/ses-1?tab=agents'));
    expect(screen.getByTestId('panel')).toHaveTextContent('agents');
  });

  it('falls back to the first panel when chat is not offered', () => {
    expect(defaultMobilePanel(['agents', 'chat', 'feed'])).toBe('chat');
    expect(defaultMobilePanel(['feed', 'findings'])).toBe('feed');
  });

  it('switches the visible panel when another tab is tapped', async () => {
    h.session = { kind: 'network', status: 'active' };
    render(inRouter(<MobileWorkspace />));
    fireEvent.click(screen.getByRole('tab', { name: 'Findings' }));
    expect(await screen.findByTestId('panel')).toHaveTextContent('findings');
    expect(screen.getByRole('tab', { name: 'Findings' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('where')).toHaveTextContent('?tab=findings');
  });

  it('opens the tab named in the URL and ignores unknown ones', () => {
    h.session = { kind: 'network', status: 'active' };
    const { unmount } = render(inRouter(<MobileWorkspace />, '/sessions/ses-1?run=r1&tab=loot'));
    expect(screen.getByTestId('panel')).toHaveTextContent('loot');
    unmount();
    render(inRouter(<MobileWorkspace />, '/sessions/ses-1?tab=nope'));
    expect(screen.getByTestId('panel')).toHaveTextContent('chat');
  });

  it('opens on the chat while planning and offers only the planning panels', () => {
    h.pendingApprovals = 0;
    h.session = { kind: 'general', status: 'planning' };
    const { rerender } = render(inRouter(<MobileWorkspace />));
    expect(screen.getByTestId('panel')).toHaveTextContent('chat');
    expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Chat',
      'Activity',
      'Files',
      'Session settings',
    ]);
    h.session = { kind: 'network', status: 'active' };
    rerender(inRouter(<MobileWorkspace />));
    expect(screen.getByTestId('panel')).toHaveTextContent('chat');
  });

  it('shows a pending approval badge on the Interceptions tab', () => {
    h.session = { kind: 'network', status: 'active' };
    h.pendingApprovals = 3;
    try {
      render(inRouter(<MobileWorkspace />));
      const badge = screen.getByLabelText('3 pending approvals');
      expect(badge).toHaveTextContent('3');
      expect(badge.closest('[role="tab"]')).toHaveTextContent('Interceptions');
    } finally {
      h.pendingApprovals = 0;
    }
  });
});
