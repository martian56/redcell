import { describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const h = vi.hoisted(() => ({
  api: {
    intel: {
      get: async () => ({
        entities: [
          { id: 'e-1', type: 'email', value: 'jane@example.com', label: '', source: 'hunter.io', meta: {}, createdAt: '2026-12-01T09:00:00Z' },
        ],
        relations: [],
      }),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: { activeSessionId: string }) => unknown) => sel({ activeSessionId: 'ses-1' }),
}));

import { IntelPanel } from './IntelPanel';

async function copyButton() {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <IntelPanel />
    </QueryClientProvider>,
  );
  return { writeText, button: await screen.findByRole('button', { name: 'Copy jane@example.com' }) };
}

describe('IntelPanel', () => {
  it('copies the full value of an entry', async () => {
    const { writeText, button } = await copyButton();
    fireEvent.click(button);
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('jane@example.com'));
  });

  it('keeps the check for the full time after a second copy', async () => {
    const { button } = await copyButton();
    const check = () => button.querySelector('.text-accent');
    vi.useFakeTimers();
    try {
      await act(async () => { fireEvent.click(button); });
      await act(() => vi.advanceTimersByTimeAsync(1400));
      await act(async () => { fireEvent.click(button); });
      await act(() => vi.advanceTimersByTimeAsync(200));
      expect(check()).not.toBeNull();
      await act(() => vi.advanceTimersByTimeAsync(1400));
      expect(check()).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('announces that the value was copied', async () => {
    const { button } = await copyButton();
    fireEvent.click(button);
    await waitFor(() => expect(button.getAttribute('aria-label')).toBe('Copied jane@example.com'));
  });

  it('wraps long values on a phone while keeping truncate on desktop', async () => {
    const longUrl = 'https://example.com/profiles/very-long-username-value-for-mobile-wrap-check-01234';
    const prev = h.api.intel.get;
    h.api.intel.get = async () => ({
      entities: [
        { id: 'e-long', type: 'profile', value: longUrl, label: '', source: 'osint', meta: {}, createdAt: '2026-12-01T09:00:00Z' },
      ],
      relations: [],
    });
    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <IntelPanel />
        </QueryClientProvider>,
      );
      const value = await screen.findByText(longUrl);
      expect(value).toHaveClass('truncate', 'phone:whitespace-normal', 'phone:[overflow-wrap:anywhere]');
    } finally {
      h.api.intel.get = prev;
    }
  });
});
