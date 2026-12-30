import type { ReactNode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { expect, it, vi } from 'vitest';
import { useDraftFiles } from '@/app/panels/chat/pending';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({ api: { sessions: { remove: vi.fn(async (_id: string) => undefined) } }, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { mutationCache } from '@/lib/query';
import { useDeleteSession } from './hooks';

async function deleteSession(id: string) {
  const qc = new QueryClient({ mutationCache });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useDeleteSession(), { wrapper });
  await act(() => result.current.mutateAsync(id));
}

it('removes the saved layout of a deleted session', async () => {
  useWorkspace.getState().openSession('ses-1');
  useWorkspace.getState().openSession('ses-2');
  await deleteSession('ses-1');
  expect(Object.keys(useWorkspace.getState().saved)).toEqual(['ses-2']);
});

it('says why a session could not be deleted and keeps its layout', async () => {
  useWorkspace.getState().openSession('ses-3');
  h.api.sessions.remove.mockRejectedValueOnce({ detail: 'This session has a run in progress. Stop it before deleting the session.' });
  await expect(deleteSession('ses-3')).rejects.toBeTruthy();
  expect(h.toast).toHaveBeenCalledExactlyOnceWith('This session has a run in progress. Stop it before deleting the session.', 'error');
  expect(Object.keys(useWorkspace.getState().saved)).toContain('ses-3');
});

it('releases the unsent files of a deleted session', async () => {
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  const draft = (id: string) => ({ id, file: new File(['x'], `${id}.png`), status: 'ready' as const, preview: `blob:${id}` });
  useDraftFiles.setState({ files: { 'ses-1': [draft('a')], 'ses-2': [draft('b')] } });
  await deleteSession('ses-1');
  expect(Object.keys(useDraftFiles.getState().files)).toEqual(['ses-2']);
  expect(revoke.mock.calls).toEqual([['blob:a']]);
  revoke.mockRestore();
});
