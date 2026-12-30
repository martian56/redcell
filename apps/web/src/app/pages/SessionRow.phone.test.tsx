import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { Session } from '@redcell/api-client';

vi.mock('@/features/hooks', () => ({
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/features/ModelFacts', () => ({ ModelFactsLine: () => null }));

import { SessionRow } from './shared';

const session = {
  id: 'ses-1', name: 'Acme web', kind: 'network', status: 'active', targets: [],
  createdAt: '2026-12-01T09:00:00Z', severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
} as unknown as Session;

const style = document.createElement('style');
style.textContent = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');

function renderCard() {
  render(
    <table className="tbl tbl-cards">
      <tbody>
        <SessionRow s={session} onOpen={() => undefined} />
      </tbody>
    </table>,
  );
  return ['Archive', 'Delete'].map((name) => getComputedStyle(screen.getByRole('button', { name })));
}

beforeEach(() => document.head.appendChild(style));
afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
  style.remove();
});

it('gives the session card actions a full tap target on a phone', () => {
  document.documentElement.classList.add('rc-phone');
  for (const button of renderCard()) {
    expect(button.minHeight).toBe('44px');
    expect(button.minWidth).toBe('44px');
  }
});

it('leaves the session row actions as they are on a desktop', () => {
  for (const button of renderCard()) {
    expect(button.minHeight).not.toBe('44px');
  }
});
