import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('./panels/PanelView', () => ({
  PanelView: ({ id }: { id: string }) => <div data-testid="panel">{id}</div>,
}));
vi.mock('@/features/hooks', () => ({
  useSession: () => ({ data: { kind: 'network', status: 'active' } }),
  usePendingApprovalCount: () => 2,
}));

import { MobileWorkspace } from './MobileWorkspace';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../styles/mobile.css'), 'utf8');
const style = document.createElement('style');
style.textContent = mobileCss;

function renderTabs() {
  render(
    <MemoryRouter initialEntries={['/sessions/ses-1']}>
      <MobileWorkspace />
    </MemoryRouter>,
  );
  return screen.getAllByRole('tab');
}

beforeEach(() => document.head.appendChild(style));
afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
  style.remove();
});

it('gives session panel tabs a 44 px minimum height on a phone', () => {
  document.documentElement.classList.add('rc-phone');
  const tabs = renderTabs();
  expect(tabs.length).toBeGreaterThan(0);
  for (const tab of tabs) {
    expect(getComputedStyle(tab).minHeight).toBe('44px');
  }
});

it('keeps the base session panel tab height unchanged without rc-phone', () => {
  const tabs = renderTabs();
  expect(tabs.length).toBeGreaterThan(0);
  for (const tab of tabs) {
    expect(getComputedStyle(tab).minHeight).toBe('34px');
  }
});

it('keeps landscape session panel tabs low while expanding their tap area across the row', () => {
  const start = mobileCss.indexOf('@media (orientation: landscape) and (max-height: 500px)');
  expect(start).toBeGreaterThanOrEqual(0);
  const block = mobileCss.slice(start, mobileCss.indexOf('\n.mws {', start));
  expect(block).toMatch(/\.rc-phone\s+\.mws-tabs\s*\{[^}]*padding:\s*4px\s+8px/s);
  expect(block).toMatch(/\.rc-phone\s+\.mws-tab\s*\{[^}]*position:\s*relative[^}]*min-height:\s*28px/s);
  expect(block).toMatch(/\.rc-phone\s+\.mws-tab::after\s*\{[^}]*content:\s*''[^}]*position:\s*absolute[^}]*inset:\s*-5px\s+-1px/s);
});
