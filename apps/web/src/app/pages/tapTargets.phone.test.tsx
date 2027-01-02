import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';

vi.mock('@/features/hooks', () => ({
  useUpdateSession: () => ({ mutate: vi.fn() }),
  useDeleteSession: () => ({ mutate: vi.fn() }),
  useSettings: () => ({ data: undefined, isPending: false }),
}));
vi.mock('@/features/ModelFacts', () => ({ ModelFactsLine: () => null }));

import { FilterMenu } from './shared';

const designCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/design.css'), 'utf8');
const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');

const style = document.createElement('style');
style.textContent = `${designCss}\n${mobileCss}`;

function renderControls() {
  const { container } = render(
    <div>
      <header className="head">
        <button type="button" className="iconbtn head-search" aria-label="Search" />
        <button type="button" className="iconbtn" aria-label="Toggle theme" />
        <button type="button" className="btn pri" aria-label="New run" />
      </header>
      <button type="button" className="btn">Action</button>
      <button type="button" className="btn sm">Small action</button>
      <button type="button" className="chip">Playbooks</button>
      <FilterMenu
        prefix="Severity: "
        value="all"
        onChange={() => undefined}
        options={[{ value: 'all', label: 'All' }]}
      />
    </div>,
  );
  return {
    search: getComputedStyle(container.querySelector('.head-search')!),
    theme: getComputedStyle(screen.getByRole('button', { name: 'Toggle theme' })),
    headPri: getComputedStyle(screen.getByRole('button', { name: 'New run' })),
    btn: getComputedStyle(screen.getByRole('button', { name: 'Action' })),
    btnSm: getComputedStyle(screen.getByRole('button', { name: 'Small action' })),
    chip: getComputedStyle(screen.getByRole('button', { name: 'Playbooks' })),
    filter: getComputedStyle(screen.getByRole('button', { name: 'Severity: All' })),
  };
}

beforeEach(() => document.head.appendChild(style));
afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
  style.remove();
});

it('gives iconbtn, btn, and chip a 44 px tap target on a phone', () => {
  document.documentElement.classList.add('rc-phone');
  const s = renderControls();

  expect(s.search.width).toBe('44px');
  expect(s.search.height).toBe('44px');
  expect(s.theme.width).toBe('44px');
  expect(s.theme.height).toBe('44px');
  expect(s.headPri.minHeight).toBe('44px');
  expect(s.btn.minHeight).toBe('44px');
  expect(s.btnSm.minHeight).toBe('44px');
  expect(s.chip.minHeight).toBe('44px');
  expect(s.filter.minHeight).toBe('44px');
});

it('leaves iconbtn, btn, and chip unchanged on a desktop', () => {
  const s = renderControls();

  expect(s.search.width).toBe('30px');
  expect(s.search.height).toBe('30px');
  expect(s.theme.width).toBe('30px');
  expect(s.theme.height).toBe('30px');
  expect(s.headPri.minHeight).not.toBe('44px');
  expect(s.btn.minHeight).not.toBe('44px');
  expect(s.btnSm.minHeight).not.toBe('44px');
  expect(s.chip.minHeight).not.toBe('44px');
  expect(s.filter.minHeight).not.toBe('44px');
});
