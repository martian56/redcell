import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({ mobile: false, openPanelWindow: vi.fn() }));

vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.mobile }));
vi.mock('@/lib/popout', () => ({ openPanelWindow: h.openPanelWindow }));

import { useJumpToQuestion } from './useJumpToQuestion';

const focusQuestion = vi.fn();
const revealPanel = vi.fn();
const ui = useUI.getState();
const workspace = useWorkspace.getState();
let search = '';

function Router({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter initialEntries={['/sessions/ses-1?run=run-1']}>
      <Where />
      {children}
    </MemoryRouter>
  );
}

function Where() {
  search = useLocation().search;
  return null;
}

function jump(messageId: string | null, runId?: string) {
  const { result } = renderHook(() => useJumpToQuestion(), { wrapper: Router });
  act(() => result.current(messageId, runId));
}

beforeEach(() => {
  vi.clearAllMocks();
  h.mobile = false;
  useUI.setState({ ...ui, activeSessionId: 'ses-1', focusQuestion }, true);
  useWorkspace.setState({ ...workspace, popped: {}, revealPanel }, true);
});

describe('useJumpToQuestion', () => {
  it('opens the chat tab on a phone and keeps the other parameters', () => {
    h.mobile = true;
    jump('msg-1');
    expect(new URLSearchParams(search).get('tab')).toBe('chat');
    expect(new URLSearchParams(search).get('run')).toBe('run-1');
    expect(revealPanel).not.toHaveBeenCalled();
    expect(focusQuestion).toHaveBeenCalledWith('msg-1');
  });

  it('reveals the chat panel on a desktop', () => {
    jump('msg-1');
    expect(revealPanel).toHaveBeenCalledWith('chat');
    expect(focusQuestion).toHaveBeenCalledWith('msg-1');
  });

  it('goes to the window of a popped out chat', () => {
    useWorkspace.setState({ popped: { chat: { sessionId: 'ses-1' } } });
    jump('msg-1', 'run-1');
    expect(h.openPanelWindow).toHaveBeenCalledWith('ses-1', 'chat', 'run-1', undefined, 'msg-1');
    expect(revealPanel).not.toHaveBeenCalled();
    expect(focusQuestion).not.toHaveBeenCalled();
  });

  it('only opens the chat when there is no message id', () => {
    jump(null);
    expect(revealPanel).toHaveBeenCalledWith('chat');
    expect(focusQuestion).not.toHaveBeenCalled();
  });
});
