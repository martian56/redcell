import { readFileSync } from 'node:fs';
import path from 'node:path';
import { beforeEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));
vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { onBeforeSignOut } from '@/lib/beforeSignOut';
import { DashboardShell } from './DashboardShell';

beforeEach(() => {
  h.client = createMockClient();
  localStorage.clear();
  document.title = 'REDCELL';
});

it('gives the unread count to the phone menu and keeps the page out of the sidebar', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/findings']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const side = screen.getByRole('complementary');
  await within(side).findByRole('button', { name: '3 unread notifications' });
  expect(within(side).queryByRole('link', { name: /notifications/i })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: 'More' }));
  const menu = screen.getByRole('dialog', { name: 'Menu' });
  expect(within(menu).getByRole('link', { name: '3 unread notifications' })).toHaveAttribute('href', '/notifications');
});

it('moves the bell to the header while the sidebar is closed', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/findings']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const side = screen.getByRole('complementary');
  const header = document.querySelector('header')!;
  expect(await within(side).findByRole('button', { name: '3 unread notifications' })).toBeInTheDocument();
  expect(within(header).queryByRole('button', { name: /notifications/i })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: 'Hide sidebar' }));
  expect(side).toHaveAttribute('inert');
  fireEvent.click(within(header).getByRole('button', { name: '3 unread notifications' }));
  expect(screen.getByRole('dialog', { name: 'Notifications' })).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Show sidebar' }));
  expect(side).not.toHaveAttribute('inert');
  expect(within(header).queryByRole('button', { name: /notifications/i })).toBeNull();
});

it('lets open panels finish before the session is closed', async () => {
  let finish: () => void = () => undefined;
  const task = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
  const forget = onBeforeSignOut(task);
  const logout = vi.spyOn(h.client.auth, 'logout');
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/findings']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByText('Sign out'));
  await act(async () => undefined);
  expect(task).toHaveBeenCalledTimes(1);
  expect(logout).not.toHaveBeenCalled();
  await act(async () => finish());
  await vi.waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
  forget();
});

it('names the New session button on a phone', async () => {
  const style = document.createElement('style');
  style.textContent = readFileSync(path.resolve(import.meta.dirname, '../styles/mobile.css'), 'utf8');
  document.head.appendChild(style);
  document.documentElement.classList.add('rc-phone');
  try {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/sessions']}>
          <DashboardShell />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const header = document.querySelector('header')!;
    expect(getComputedStyle(within(header).getByText('New session')).display).toBe('none');
    expect(within(header).getByRole('button', { name: 'New session' })).toBeInTheDocument();
  } finally {
    document.documentElement.classList.remove('rc-phone');
    style.remove();
  }
});

it('updates document.title across routes, uses the session name, and restores base title on unmount', async () => {
  const { unmount } = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/findings']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(document.title).toBe('Findings - REDCELL');

  fireEvent.click(within(screen.getByRole('complementary')).getByRole('link', { name: 'Sessions' }));
  expect(document.title).toBe('Sessions - REDCELL');

  unmount();
  expect(document.title).toBe('REDCELL');

  const sessionView = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/sessions/ses-acme']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(document.title).toBe('Session - REDCELL');
  await vi.waitFor(() => expect(document.title).toBe('ACME External Q3 - REDCELL'));

  sessionView.unmount();
  expect(document.title).toBe('REDCELL');
});

it('keeps the base REDCELL title for unknown routes and formats detail routes', () => {
  const unknown = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/does-not-exist']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(document.title).toBe('REDCELL');
  unknown.unmount();

  const server = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/servers/srv-1']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(document.title).toBe('Server - REDCELL');
  server.unmount();
});

it('lets Waiting for you win over the session title and restores the session title afterwards', async () => {
  const baseGet = h.client.runs.get.bind(h.client.runs);
  let waiting = true;
  vi.spyOn(h.client.runs, 'get').mockImplementation(async (id) => {
    const run = await baseGet(id);
    if (!run || id !== 'run-acme-1') return run;
    return {
      ...run,
      waitingForOperator: waiting
        ? { messageId: 'msg-q', askedAt: '2026-12-02T10:05:00Z', question: 'Continue?' }
        : null,
    };
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { unmount } = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/sessions/ses-acme']}>
        <DashboardShell />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await vi.waitFor(() => expect(document.title).toBe('Waiting for you - REDCELL'));
  await vi.waitFor(() => expect(qc.getQueryData(['session', 'ses-acme'])).toBeDefined());

  // Session name updates while waiting: waiting title still wins.
  await act(async () => {
    const cur = qc.getQueryData<Record<string, unknown>>(['session', 'ses-acme'])!;
    qc.setQueryData(['session', 'ses-acme'], { ...cur, name: 'ACME Renamed' });
  });
  expect(document.title).toBe('Waiting for you - REDCELL');

  // When the run stops waiting, the current session title is restored.
  waiting = false;
  await act(async () => {
    await qc.invalidateQueries({ queryKey: ['run', 'run-acme-1'] });
  });
  await vi.waitFor(() => expect(document.title).toBe('ACME Renamed - REDCELL'));

  // Leaving while waiting again restores the destination route's title.
  waiting = true;
  await act(async () => {
    await qc.invalidateQueries({ queryKey: ['run', 'run-acme-1'] });
  });
  await vi.waitFor(() => expect(document.title).toBe('Waiting for you - REDCELL'));
  fireEvent.click(within(screen.getByRole('complementary')).getByRole('link', { name: 'Findings' }));
  expect(document.title).toBe('Findings - REDCELL');

  unmount();
  expect(document.title).toBe('REDCELL');
});
