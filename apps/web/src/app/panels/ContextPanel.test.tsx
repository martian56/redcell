import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { useUI } from '@/store/ui';

vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: { id: 'ses-1', noiseProfile: 'balanced' } }),
  useAgentGraph: () => ({ data: undefined }),
  useFindings: () => ({
    data: [{ id: 'F-1', title: 'SQL injection', location: '/login', severity: 'high', status: 'candidate', remediation: 'Use bound parameters.' }],
  }),
}));
vi.mock('@/features/contextHooks', () => ({ useLiveUsage: () => undefined }));
vi.mock('./agents/AgentWatch', () => ({ AgentWatch: () => null }));

import { ContextPanel } from './ContextPanel';

it('shows a selected finding without buttons that do nothing', () => {
  useUI.setState({ activeSessionId: 'ses-1', selection: { type: 'finding', id: 'F-1' } });
  render(<ContextPanel />);
  expect(screen.getByRole('heading', { name: 'SQL injection' })).toBeInTheDocument();
  expect(screen.getByText('Use bound parameters.')).toBeInTheDocument();
  expect(screen.queryAllByRole('button')).toEqual([]);
});
