import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type Agent, type ApiClient, type Decision } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';
import { AgentWatch } from './AgentWatch';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  useApi: () => h.client,
}));

const AGENT: Agent = {
  id: 'ag-web',
  runId: 'run-1',
  name: 'web',
  role: 'executor',
  status: 'done',
  action: '',
  calls: 1,
  startedAt: '2026-12-29T00:00:00Z',
  finishedAt: '2026-12-29T00:01:00Z',
};

const LONG_OUTPUT = Array.from({ length: 12 }, (_, i) => `line ${i + 1}`).join('\n');

function makeStep(overrides: Partial<Decision>): Decision {
  return {
    id: 'dec-1',
    runId: 'run-1',
    sessionId: 'ses-1',
    agent: 'web',
    agentId: 'ag-web',
    intent: 'Inspect output',
    tool: 'shell',
    args: 'cat output.txt',
    resultSummary: '',
    outcome: 'ok',
    rationale: '',
    tokens: 10,
    ts: '2026-12-29T00:00:10Z',
    ...overrides,
  };
}

function renderWithStep(step: Decision) {
  const base = createMockClient();
  h.client = {
    ...base,
    runs: {
      ...base.runs,
      decisions: async () => [step],
      plan: async () => [],
    },
    events: {
      ...base.events,
      history: async () => [],
      subscribe: () => () => undefined,
    },
  };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AgentWatch agent={AGENT} now={Date.now()} findings={[]} onFinding={vi.fn()} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  h.client = createMockClient();
  useToasts.setState({ toasts: [] });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('AgentWatch step output copy button', () => {
  it('copies the full output even while only the preview is shown', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderWithStep(makeStep({ resultSummary: LONG_OUTPUT }));

    const copyBtn = await screen.findByRole('button', { name: 'Copy output' });
    expect(screen.getByRole('button', { name: 'Show all output' })).toHaveAttribute('aria-expanded', 'false');
    expect(copyBtn).toHaveClass('phone:min-h-[var(--rc-tap-min)]', 'phone:min-w-[var(--rc-tap-min)]');

    fireEvent.click(copyBtn);
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(LONG_OUTPUT));
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Copy output' })).toBeInTheDocument(), {
      timeout: 2500,
    });
  });

  it('shows a toast when the browser refuses clipboard access', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    renderWithStep(makeStep({ id: 'dec-2', args: 'whoami', resultSummary: 'root' }));

    const copyBtn = await screen.findByRole('button', { name: 'Copy output' });
    fireEvent.click(copyBtn);
    await waitFor(() => expect(useToasts.getState().toasts[0]?.title).toBe('Could not copy to clipboard'));
    expect(screen.getByRole('button', { name: 'Copy output' })).toBeInTheDocument();
  });
});
