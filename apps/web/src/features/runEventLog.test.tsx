import { expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { EventMsg } from '@redcell/api-client';

const h = vi.hoisted(() => ({ api: null as unknown }));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useRunEventLog } from './hooks';

const event = (id: string, minute: number): EventMsg => ({
  id, runId: 'run-1', source: 'recon', type: 'tool', text: id, ts: `2026-12-01T09:0${minute}:00Z`,
});

it('drops the oldest events, not newer history, when a retry fills the log', async () => {
  let emit: (e: EventMsg) => void = () => undefined;
  const history = vi.fn<() => Promise<EventMsg[]>>().mockRejectedValueOnce(new Error('503'));
  h.api = {
    events: {
      history,
      subscribe: (_run: string, cb: (e: EventMsg) => void) => {
        emit = cb;
        return () => undefined;
      },
    },
  };
  const { result } = renderHook(() => useRunEventLog('run-1', 3));
  await waitFor(() => expect(result.current.failed).toBe(true));
  act(() => emit(event('old', 1)));
  act(() => emit(event('live', 3)));
  expect(result.current.events.map((e) => e.id)).toEqual(['live', 'old']);

  history.mockResolvedValueOnce([event('newest', 4), event('live', 3), event('middle', 2)]);
  await act(async () => void result.current.retry());
  await waitFor(() => expect(result.current.failed).toBe(false));
  expect(result.current.events.map((e) => e.id)).toEqual(['newest', 'live', 'middle']);
});
