import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient, type EngagementMemory, type KnowledgeEntry } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { KnowledgePage } from './KnowledgePage';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');
const style = document.createElement('style');

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <KnowledgePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const labels = (row: HTMLElement) =>
  [...row.querySelectorAll('td[data-label]')]
    .filter((cell) => getComputedStyle(cell).display !== 'none')
    .map((cell) => cell.getAttribute('data-label'));

beforeEach(() => {
  h.client = createMockClient();
  style.textContent = mobileCss;
  document.head.appendChild(style);
  document.documentElement.classList.add('rc-phone');
});

afterEach(() => {
  document.documentElement.classList.remove('rc-phone');
  style.remove();
});

it('shows knowledge entries as cards with every column labelled on a phone', async () => {
  const now = new Date().toISOString();
  const entry = (id: string, tags: string[]) =>
    ({ id, content: `entry ${id}`, category: 'technique', source: 'operator', confidence: 0.8, tags,
       sourceSessions: [], createdAt: now, updatedAt: now }) as unknown as KnowledgeEntry;
  vi.spyOn(h.client.memory, 'knowledge').mockResolvedValue([entry('one', ['web', 'sqli']), entry('two', [])]);
  renderAt('/knowledge');

  const tagged = (await screen.findByRole('button', { name: 'entry one' })).closest('tr') as HTMLElement;
  const untagged = screen.getByRole('button', { name: 'entry two' }).closest('tr') as HTMLElement;
  expect(getComputedStyle(tagged).display).toBe('grid');
  expect(labels(tagged)).toEqual(['Category', 'Origin', 'Confidence', 'Tags', 'Updated']);
  expect(within(tagged).getByText('web, sqli')).toBeInTheDocument();
  expect(labels(untagged)).toEqual(['Category', 'Origin', 'Confidence', 'Updated']);
  expect(within(tagged).getByRole('button', { name: 'Delete' }).closest('td')).toHaveClass('panel-card-actions');
});

it('shows engagement history as cards with every column labelled on a phone', async () => {
  const memory = {
    id: 'mem-1', sessionId: 'ses-acme', runId: 'run-1', summary: 'Found an open admin panel', category: 'web',
    tags: ['admin', 'auth', 'panel', 'http'], createdAt: new Date().toISOString(),
  } as unknown as EngagementMemory;
  vi.spyOn(h.client.memory, 'engagements').mockResolvedValue([memory]);
  renderAt('/knowledge?tab=engagements');

  const row = (await screen.findByRole('button', { name: 'Found an open admin panel' })).closest('tr') as HTMLElement;
  expect(getComputedStyle(row).display).toBe('grid');
  expect(labels(row)).toEqual(['Category', 'Tags', 'Date']);
  expect(within(row).getByText('admin, auth, panel +1')).toBeInTheDocument();
});
