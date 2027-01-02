import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { EventMsg, ListQuery, RunStatus } from '@redcell/api-client';

const h = vi.hoisted(() => ({ api: null as unknown }));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useUI } from '@/store/ui';
import { LiveFeedPanel } from './LiveFeedPanel';

function makeEvents(count: number): EventMsg[] {
  return Array.from({ length: count }, (_, i) => {
    const n = count - i;
    return {
      id: `ev-${n}`,
      runId: 'run-1',
      source: 'recon',
      type: 'tool',
      text: `step ${n}`,
      ts: new Date(Date.UTC(2026, 11, 1, 9, 0, n)).toISOString(),
    };
  });
}

function mockEvents(store: EventMsg[], status: RunStatus = 'running') {
  const history = vi.fn(async (_runId: string, params?: ListQuery) => {
    const offset = params?.offset ?? 0;
    const limit = params?.limit ?? store.length;
    return store.slice(offset, offset + limit);
  });
  h.api = {
    events: {
      history,
      subscribe: () => () => undefined,
    },
    runs: {
      get: vi.fn(async (id: string) => ({ id, status })),
    },
  };
  return history;
}

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LiveFeedPanel />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useUI.setState({ activeRunId: 'run-1' });
});

afterEach(() => {
  useUI.setState({ activeRunId: null });
});

it('loads older events when clicking Show earlier without hiding current rows, then hides the button', async () => {
  const store = makeEvents(120);
  const history = mockEvents(store);
  renderPanel();

  expect(await screen.findByText('step 120')).toBeInTheDocument();
  expect(screen.getByText('step 41')).toBeInTheDocument();
  expect(screen.queryByText('step 40')).toBeNull();

  const btn = screen.getByRole('button', { name: 'Show earlier' });
  expect(btn).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

  let resolvePage: (rows: EventMsg[]) => void = () => undefined;
  history.mockImplementationOnce(() => new Promise((r) => { resolvePage = r; }));

  fireEvent.click(btn);
  const loadingBtn = await screen.findByRole('button', { name: 'Loading...' });
  expect(loadingBtn).toBeDisabled();
  expect(loadingBtn).toHaveAttribute('aria-busy', 'true');
  expect(screen.getByText('step 120')).toBeInTheDocument();
  expect(screen.getByText('step 41')).toBeInTheDocument();

  await act(async () => resolvePage(store.slice(80, 120)));

  expect(await screen.findByText('step 40')).toBeInTheDocument();
  expect(screen.getByText('step 1')).toBeInTheDocument();
  expect(screen.getByText('step 120')).toBeInTheDocument();
  expect(history).toHaveBeenLastCalledWith('run-1', { limit: 80, offset: 80 });
  expect(screen.queryByRole('button', { name: 'Show earlier' })).toBeNull();
});

it('hides Show earlier when there are fewer than 80 events', async () => {
  mockEvents(makeEvents(25));
  renderPanel();

  expect(await screen.findByText('step 25')).toBeInTheDocument();
  expect(screen.getByText('step 1')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Show earlier' })).toBeNull();
});

it('hides Show earlier once a run with exactly 80 events returns no older rows', async () => {
  mockEvents(makeEvents(80));
  renderPanel();

  expect(await screen.findByText('step 80')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Show earlier' }));

  await waitFor(() => expect(screen.queryByRole('button', { name: 'Show earlier' })).toBeNull());
  expect(screen.getByText('step 80')).toBeInTheDocument();
  expect(screen.getByText('step 1')).toBeInTheDocument();
});

it('keeps current rows and shows an error when loading earlier events fails, then retries', async () => {
  const store = makeEvents(95);
  const history = mockEvents(store);
  renderPanel();

  expect(await screen.findByText('step 95')).toBeInTheDocument();
  history.mockRejectedValueOnce(new Error('503'));

  fireEvent.click(screen.getByRole('button', { name: 'Show earlier' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not load earlier activity.');
  expect(screen.getByText('step 95')).toBeInTheDocument();
  expect(screen.getByText('step 16')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Show earlier' }));
  expect(await screen.findByText('step 1')).toBeInTheDocument();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Show earlier' })).toBeNull();
});

it('shows a spinner instead of Waiting for activity while history is still loading', async () => {
  h.api = {
    events: {
      history: vi.fn(() => new Promise<EventMsg[]>(() => undefined)),
      subscribe: () => () => undefined,
    },
    runs: {
      get: vi.fn(async (id: string) => ({ id, status: 'running' as const })),
    },
  };
  const { container } = renderPanel();

  expect(await screen.findByRole('status', { name: 'Loading activity' })).toBeInTheDocument();
  expect(container.querySelector('.animate-spin')).toBeInTheDocument();
  expect(screen.queryByText('Waiting for activity.')).toBeNull();
  expect(screen.queryByText('This run has no recorded activity.')).toBeNull();
});

it('says a completed run has no recorded activity when history resolves empty', async () => {
  mockEvents([], 'completed');
  renderPanel();

  expect(await screen.findByText('This run has no recorded activity.')).toBeInTheDocument();
  expect(screen.queryByRole('status', { name: 'Loading activity' })).toBeNull();
});

it('says Waiting for activity on a running run once empty history resolves', async () => {
  mockEvents([], 'running');
  renderPanel();

  expect(await screen.findByText('Waiting for activity.')).toBeInTheDocument();
  expect(screen.queryByRole('status', { name: 'Loading activity' })).toBeNull();
});
