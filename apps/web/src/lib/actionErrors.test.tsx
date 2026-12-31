import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider, onlineManager, useMutation } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const h = vi.hoisted(() => {
  const answers: Record<string, unknown> = {};
  const api = new Proxy({} as Record<string, unknown>, {
    get: (_t, area: string) =>
      new Proxy({}, {
        get: (_a, key: string) =>
          answers[`${area}.${key}`] ??
          (async () => {
            throw new TypeError('Failed to fetch');
          }),
      }),
  });
  return { answers, api };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useToasts } from '@/components/ui/toast';
import {
  useDeleteFile,
  useDeleteReport,
  useDeleteSession,
  useMergeFindings,
  useOpenShell,
  useRetestAllFindings,
  useRetestFinding,
  useRun,
  useRunControls,
  useSaveSettings,
  useSetFindingStatus,
} from '@/features/hooks';
import { ServerDetailPage } from '@/app/pages/ServerDetailPage';
import { SessionRow } from '@/app/pages/shared';
import { failureMessage, queryClient } from './query';

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={queryClient}>
    <MemoryRouter>{children}</MemoryRouter>
  </QueryClientProvider>
);
const toasts = () => useToasts.getState().toasts.map((t) => t.title);
const refused = (detail: string) => async () => {
  throw Object.assign(new Error('409 Conflict on /x'), { status: 409, detail });
};

beforeEach(() => useToasts.setState({ toasts: [] }));
afterEach(() => {
  for (const key of Object.keys(h.answers)) delete h.answers[key];
  onlineManager.setOnline(true);
  queryClient.clear();
});

describe('an action the server did not accept', () => {
  it.each<[string, () => { mutate: (v: never) => void }, unknown]>([
    ['Could not update the finding.', useSetFindingStatus, { id: 'f', status: 'verified' }],
    ['Could not merge the findings.', useMergeFindings, { primaryId: 'f', duplicateIds: ['g'] }],
    ['Could not start the retest.', useRetestFinding, { sessionId: 's', findingId: 'f' }],
    ['Could not start the retests.', useRetestAllFindings, 's'],
    ['Could not delete the report.', () => useDeleteReport('s'), 'r'],
    ['Could not delete the file.', () => useDeleteFile('s'), 'f'],
    ['Could not open a shell.', () => useOpenShell('s'), undefined],
    ['Could not delete the session.', useDeleteSession, 's'],
  ])('says "%s"', async (message, useAction, input) => {
    const { result } = renderHook(useAction, { wrapper });
    act(() => result.current.mutate(input as never));
    await waitFor(() => expect(toasts()).toEqual([message]));
  });

  it('prefers what the server said', async () => {
    h.answers['findings.retest'] = refused('A retest is already running');
    const { result } = renderHook(useRetestFinding, { wrapper });
    act(() => result.current.mutate({ sessionId: 's', findingId: 'f' }));
    await waitFor(() => expect(toasts()).toEqual(['A retest is already running']));
  });

  it('is reported once when the screen or the action handles it', async () => {
    const saving = renderHook(useSaveSettings, { wrapper });
    act(() => saving.result.current.mutate({} as never));
    await waitFor(() => expect(saving.result.current.isError).toBe(true));
    expect(toasts()).toEqual([]);
    const controls = renderHook(useRunControls, { wrapper });
    act(() => controls.result.current.pause.mutate('r'));
    await waitFor(() => expect(controls.result.current.pause.isError).toBe(true));
    expect(toasts()).toEqual(['Could not pause the run.']);
  });

  it('is reported for an action with no message of its own', async () => {
    const { result } = renderHook(() => useMutation({ mutationFn: async () => Promise.reject(new TypeError('x')) }), { wrapper });
    act(() => result.current.mutate());
    await waitFor(() => expect(toasts()).toEqual(['Could not reach the server. Try again in a moment.']));
    expect(failureMessage(Object.assign(new Error('500'), { status: 500 }))).toBe(
      'The server could not do that. Try again in a moment.',
    );
  });

  it('is not held back while the browser thinks it is offline', async () => {
    onlineManager.setOnline(false);
    const { result } = renderHook(useRunControls, { wrapper });
    act(() => result.current.stop.mutate('r'));
    await waitFor(() => expect(toasts()).toEqual(['Could not stop the run.']));
  });
});

describe('stopping a run', () => {
  it('counts as stopping until the run reads back as stopped', async () => {
    let answer: (r: unknown) => void = () => undefined;
    h.answers['runs.stop'] = () => new Promise((r) => (answer = r));
    let readBack: (r: unknown) => void = () => undefined;
    h.answers['runs.get'] = () => new Promise((r) => (readBack = r));
    queryClient.setQueryData(['run', 'r'], { id: 'r', sessionId: 's', status: 'running' });
    const { result } = renderHook(() => ({ run: useRun('r').data, controls: useRunControls(), chat: useRunControls() }), { wrapper });
    act(() => result.current.chat.stop.mutate('r'));
    await waitFor(() => expect(result.current.controls.stopping).toEqual(['r']));
    const stopped = { id: 'r', sessionId: 's', status: 'stopped' };
    await act(async () => answer(stopped));
    await waitFor(() => expect(result.current.run?.status).toBe('stopped'));
    expect(result.current.controls.stopping).toEqual(['r']);
    await act(async () => readBack(stopped));
    await waitFor(() => expect(result.current.controls.stopping).toEqual([]));
  });
});

describe('screens after a refused action', () => {
  it('keeps the edit form open when the server could not be saved', async () => {
    h.answers['servers.get'] = async () => ({ id: 'srv', name: 'Edge', host: '10.0.0.1', status: 'connected', runningSessions: 0 });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/servers/srv']}>
          <Routes>
            <Route path="/servers/:id" element={<ServerDetailPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Could not save the server.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeInTheDocument();
    expect(toasts()).toEqual([]);
  });

  it('says so when a session could not be archived', async () => {
    const session = {
      id: 's', name: 'Acme', client: '', kind: 'general', status: 'active', targets: [], scope: [], findingsCount: 0,
      severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 }, createdAt: '2026-12-01T09:00:00Z',
    };
    render(
      <table>
        <tbody>
          <SessionRow s={session as never} onOpen={() => undefined} />
        </tbody>
      </table>,
      { wrapper },
    );
    fireEvent.click(screen.getByRole('button', { name: 'Archive Acme' }));
    await waitFor(() => expect(toasts()).toEqual(['Could not archive the session.']));
  });
});
