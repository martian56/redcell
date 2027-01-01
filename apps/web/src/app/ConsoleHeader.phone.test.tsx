import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const h = vi.hoisted(() => ({ status: 'active' }));
const idle = { mutate: vi.fn(), isPending: false };
vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: { id: 'ses-1', name: 'Acme', client: '', kind: 'general', status: h.status, servers: [] } }),
  useRun: () => ({ data: { id: 'run-1', kind: 'engagement', status: 'completed', phase: 'Recon', model: 'm', tokens: 10, costUsd: 0.04 } }),
  useRuns: () => ({ data: undefined }),
  useElapsed: () => 0,
  useModelFacts: () => undefined,
  useRunControls: () => ({ pause: idle, resume: idle, stop: idle, stopping: [] }),
  useCoverageStats: () => ({ data: undefined }),
  useEngagementMemories: () => ({ data: undefined }),
  useStartSession: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));
vi.mock('./RunSwitcher', async (original) => ({
  ...(await original<typeof import('./RunSwitcher')>()),
  RunSwitcher: () => null,
}));
vi.mock('./NewRunDialog', () => ({ NewRunDialog: () => null }));

import { ConsoleHeader } from './ConsoleHeader';

const style = document.createElement('style');
style.textContent = readFileSync(path.resolve(import.meta.dirname, '../styles/mobile.css'), 'utf8');

beforeEach(() => document.head.appendChild(style));
afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
  style.remove();
});

function renderHeader() {
  render(
    <MemoryRouter>
      <header className="head">
        <ConsoleHeader sessionId="ses-1" />
      </header>
    </MemoryRouter>,
  );
}

it.each([
  ['planning', 'Start run'],
  ['active', 'New run'],
])('names the main button of a session that is %s', (status, name) => {
  h.status = status;
  document.documentElement.classList.add('rc-phone');
  renderHeader();
  expect(getComputedStyle(screen.getByText(name)).display).toBe('none');
  expect(screen.getByRole('button', { name })).toBeInTheDocument();
});
