import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { expect, it, vi } from 'vitest';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({ api: { sessions: { remove: vi.fn(async () => undefined) } } }));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useDeleteSession } from './hooks';

it('removes the saved layout of a deleted session', async () => {
  useWorkspace.getState().openSession('ses-1');
  useWorkspace.getState().openSession('ses-2');
  const qc = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useDeleteSession(), { wrapper });
  await act(() => result.current.mutateAsync('ses-1'));
  expect(Object.keys(useWorkspace.getState().saved)).toEqual(['ses-2']);
});
