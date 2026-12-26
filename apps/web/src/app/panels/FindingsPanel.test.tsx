import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useUI } from '@/store/ui';

const h = vi.hoisted(() => {
  const mutation = { mutate: vi.fn(), isPending: false };
  return { mutation, setStatus: { mutate: vi.fn(), isPending: false } };
});

vi.mock('@/lib/api', () => ({ useApi: () => ({}) }));
vi.mock('@/features/hooks', () => ({
  useFindings: () => ({
    data: [{ id: 'F-1', title: 'SQL injection', location: '/login', severity: 'high', status: 'candidate' }],
  }),
  useSetFindingStatus: () => h.setStatus,
  useMergeFindings: () => h.mutation,
  useRetestFinding: () => h.mutation,
  useRetestAllFindings: () => h.mutation,
  useEvidence: () => ({ data: [] }),
  useFindingFiles: () => ({ data: [] }),
}));

import { FindingsPanel } from './FindingsPanel';

beforeEach(() => useUI.setState({ activeSessionId: 'ses-1', selection: null }));

it('opens and closes a finding with the keyboard', () => {
  render(<FindingsPanel />);
  const row = screen.getByText('SQL injection').closest('tr')!;
  expect(row).toHaveAttribute('tabindex', '0');
  fireEvent.keyDown(row, { key: 'Enter' });
  expect(useUI.getState().selection).toEqual({ type: 'finding', id: 'F-1' });
  expect(row).toHaveAttribute('aria-expanded', 'true');
  fireEvent.keyDown(row, { key: ' ' });
  expect(useUI.getState().selection).toBeNull();
});

it('leaves the keys of the buttons inside a finding row alone', () => {
  render(<FindingsPanel />);
  fireEvent.keyDown(screen.getByRole('button', { name: 'Verify' }), { key: 'Enter' });
  expect(useUI.getState().selection).toBeNull();
});
