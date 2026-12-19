import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';

vi.mock('@/app/AuthGate', () => ({ AuthGate: ({ children }: { children: ReactNode }) => <>{children}</> }));
vi.mock('@/app/LiveNotifier', () => ({ LiveNotifier: () => null }));
vi.mock('@/app/DashboardShell', async () => {
  const { Outlet } = await import('react-router-dom');
  return { DashboardShell: () => <Outlet /> };
});
vi.mock('@/app/pages/StartPage', () => ({ StartPage: () => <div>start view</div> }));

import { App } from '@/App';

describe('old new session route', () => {
  it('redirects /sessions/new to the start view', async () => {
    window.history.pushState({}, '', '/sessions/new');
    render(<App />);
    expect(await screen.findByText('start view')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/new');
  });
});
