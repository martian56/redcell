import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { Session } from '@redcell/api-client';

vi.mock('@/features/hooks', () => ({
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/features/ModelFacts', () => ({ ModelFactsLine: () => null }));

import { SessionRow, sessionHref } from './shared';

const base = {
  id: 'ses-1',
  name: 'Acme web',
  client: 'Acme',
  kind: 'network',
  status: 'active',
  runStatus: 'running',
  scope: [],
  targets: [],
  createdAt: '2026-12-01T09:00:00Z',
  noiseProfile: 'balanced',
  interceptionMode: 'autonomous',
  findingsCount: 0,
  severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
  servers: [],
} as unknown as Session;

const waiting = {
  ...base,
  waitingRunId: 'run-2',
  waitingForOperator: { messageId: 'msg-q', askedAt: '2026-12-01T10:00:00Z', question: 'Raise to full?' },
} as Session;

function renderRow(s: Session) {
  return render(
    <table>
      <tbody>
        <SessionRow s={s} onOpen={() => undefined} />
      </tbody>
    </table>,
  );
}

describe('SessionRow waiting for the operator', () => {
  it('shows the plain status when no run is waiting', () => {
    renderRow(base);
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.queryByText('Waiting for you')).toBeNull();
    expect(sessionHref(base)).toBe('/sessions/ses-1');
  });

  it('shows the waiting status and opens the waiting question', () => {
    const { container } = renderRow(waiting);
    expect(screen.getByText('Waiting for you')).toHaveClass('status', 'waiting');
    expect(container.querySelector('.sd')).toHaveClass('waiting');
    expect(sessionHref(waiting)).toBe('/sessions/ses-1?run=run-2&ask=msg-q');
  });

  it('announces a status change politely with the session name', () => {
    const row = (s: Session) => (
      <table>
        <tbody>
          <SessionRow s={s} onOpen={() => undefined} />
        </tbody>
      </table>
    );
    const { rerender } = render(row(base));
    const region = screen.getByRole('status', { name: 'Acme web status' });
    expect(region).toHaveTextContent('Acme web: Running');
    rerender(row({ ...base, runStatus: 'paused' } as Session));
    expect(screen.getByRole('status', { name: 'Acme web status' })).toBe(region);
    expect(region).toHaveTextContent('Acme web: Paused');
  });

  it('shows Waiting for approval and opens the pending approval', () => {
    const approvalSession = {
      ...base,
      waitingRunId: 'run-2',
      waitingForOperator: {
        kind: 'approval' as const,
        messageId: null,
        askedAt: '2026-12-01T10:00:00Z',
        question: '',
        eventId: 'ie-7',
        toolName: 'shell_exec',
        pendingCount: 1,
      },
    } as Session;
    const { container } = renderRow(approvalSession);
    expect(screen.getByText('Waiting for approval')).toHaveClass('status', 'waiting');
    expect(container.querySelector('.sd')).toHaveClass('waiting');
    expect(sessionHref(approvalSession)).toBe('/sessions/ses-1?run=run-2&approve=ie-7');
  });
});

describe('SessionRow with the keyboard', () => {
  it('opens from the row but not from the buttons inside it', () => {
    const onOpen = vi.fn();
    render(
      <table>
        <tbody>
          <SessionRow s={base} onOpen={onOpen} />
        </tbody>
      </table>,
    );
    for (const name of ['Archive Acme web', 'Delete Acme web']) {
      expect(fireEvent.keyDown(screen.getByRole('button', { name }), { key: 'Enter' })).toBe(true);
      expect(fireEvent.keyDown(screen.getByRole('button', { name }), { key: ' ' })).toBe(true);
    }
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByText('Acme web').closest('tr')!, { key: 'Enter' });
    expect(onOpen).toHaveBeenCalledTimes(1);
  });
});
