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
import { setLeaveGuard } from '@/lib/leaveGuard';
import { DashboardShell } from './DashboardShell';

beforeEach(() => {
  h.client = createMockClient();
  localStorage.clear();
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

it('asks the open page before signing out', async () => {
  let leave: () => void = () => undefined;
  const clear = setLeaveGuard((_to, proceed) => {
    leave = proceed;
    return true;
  });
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
  expect(logout).not.toHaveBeenCalled();
  await act(async () => leave());
  await vi.waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
  clear();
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
