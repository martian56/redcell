import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { CoverageHostEntry, Host } from '@redcell/api-client';

const h = vi.hoisted(() => ({ pct: 0, hosts: [] as CoverageHostEntry[] }));

vi.mock('@/features/hooks', () => ({
  useCoverageStats: () => ({ data: { totalHosts: 2, testedHosts: 1, coveragePct: h.pct, totalHits: 3 }, isLoading: false }),
  useCoverageHosts: () => ({ data: h.hosts, isLoading: false }),
  useFindings: () => ({ data: [] }),
  useLoot: () => ({ data: [] }),
}));

import { CoveragePanel } from './CoveragePanel';
import { HostDetail } from './HostDetail';

const tokens = readFileSync(resolve(import.meta.dirname, '../../styles/tokens.css'), 'utf8');

function expectDefined(value: string | null, name: string) {
  expect(value).toBe(`var(${name})`);
  expect(tokens).toContain(`${name}:`);
}

const entry = (id: string, tested: boolean): CoverageHostEntry =>
  ({ hostId: id, host: `${id}.lab`, ip: null, tested, tools: [], hits: 0, lastTested: null }) as unknown as CoverageHostEntry;

const dotOf = (el: HTMLElement) => el.querySelector<HTMLElement>('.rounded-full')!.style.background;

beforeEach(() => {
  h.pct = 50;
  h.hosts = [entry('web', true), entry('db', false)];
});

it.each([
  [80, '--ok'],
  [50, '--med'],
  [10, '--crit'],
])('draws the coverage ring at %s%% in a defined color', (pct, name) => {
  h.pct = pct;
  const { container } = render(<CoveragePanel />);
  const [track, ring] = [...container.querySelectorAll('circle')];
  expectDefined(track!.getAttribute('stroke'), '--line');
  expectDefined(ring!.getAttribute('stroke'), name);
});

it('marks tested and untested hosts in defined colors', () => {
  render(<CoveragePanel />);
  expectDefined(dotOf(screen.getByText('web.lab').closest('tr')!), '--ok');
  expectDefined(dotOf(screen.getByText('db.lab').closest('tr')!), '--crit');
});

it.each([
  ['web', 'Tested', '--ok'],
  ['db', 'Not tested', '--crit'],
])('marks the host %s as %s in its details', (id, text, name) => {
  const host: Host = { id, sessionId: 'ses-1', host: `${id}.lab`, ports: [], tech: [], source: 'nmap' };
  render(<HostDetail host={host} sessionId="ses-1" onBack={() => undefined} />);
  expectDefined(dotOf(screen.getByText(text)), name);
});
