import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const h = vi.hoisted(() => ({ status: 'planning', costUsd: 0.04, facts: undefined as null | undefined }));
const idle = { mutate: vi.fn(), isPending: false };

vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: { id: 'ses-1', name: 'Acme', client: '', kind: 'general', status: h.status, servers: [] } }),
  useRun: () => ({ data: { id: 'run-1', kind: 'planning', status: 'planning', phase: 'Planning', model: 'm', tokens: 10, costUsd: h.costUsd } }),
  useRuns: () => ({ data: undefined }),
  useElapsed: () => 0,
  useModelFacts: () => h.facts,
  useRunControls: () => ({ pause: idle, resume: idle, stop: idle, stopping: [] }),
  useCoverageStats: () => ({ data: undefined }),
  useEngagementMemories: () => ({ data: undefined }),
  useStartSession: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));
vi.mock('./RunSwitcher', () => ({ RunSwitcher: () => null, runStatusWord: (s: string) => s }));
vi.mock('./NewRunDialog', () => ({ NewRunDialog: () => null }));

import { ConsoleHeader } from './ConsoleHeader';

describe('ConsoleHeader while planning', () => {
  it('shows the planning cost without a timer and offers Start run', () => {
    render(
      <MemoryRouter>
        <ConsoleHeader sessionId="ses-1" />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: 'Run details: $0.04' })).toHaveTextContent(/^\$0\.04$/);
    expect(screen.queryByText(/00:00:00/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Start run' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New run' })).toBeNull();
  });

  it('says the cost is unknown for a model nobody priced', () => {
    Object.assign(h, { costUsd: 0, facts: null });
    render(
      <MemoryRouter>
        <ConsoleHeader sessionId="ses-1" />
      </MemoryRouter>,
    );
    const details = screen.getByRole('button', { name: /^Run details: / });
    expect(details).toHaveTextContent(/^Cost unknown$/);
    fireEvent.click(details);
    expect(screen.getByText('Unknown')).toBeInTheDocument();
    expect(screen.getByText('Not in the catalog. Price and context size are unknown.')).toBeInTheDocument();
    Object.assign(h, { costUsd: 0.04, facts: undefined });
  });
});
