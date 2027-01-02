import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const idle = { mutate: vi.fn(), isPending: false };
vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: { id: 'ses-1', name: 'Acme', client: '', kind: 'general', status: 'active', servers: [] } }),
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

it('hides the whole menu for report, panels and layout on a phone', () => {
  document.documentElement.classList.add('rc-phone');
  renderHeader();
  expect(screen.queryByRole('button', { name: 'Report, panels and layout' })).toBeNull();
});

it('keeps the menu on a desktop', () => {
  renderHeader();
  expect(screen.getByRole('button', { name: 'Report, panels and layout' })).toBeInTheDocument();
});
