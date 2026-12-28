import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Finding } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const finding = (id: string, title: string, cvss: number) => ({
    id,
    sessionId: 's1',
    title,
    severity: 'high',
    cvss,
    location: '10.0.0.5',
    status: 'candidate',
    createdAt: '2026-12-01T00:00:00Z',
  });
  const findings = [finding('find-1', 'SQL injection', 8.8), finding('find-2', 'Weak TLS', 7.1)] as Finding[];
  return {
    phone: false,
    api: {
      sessions: { list: vi.fn(async () => [{ id: 's1', name: 'Lab', findingsCount: 2 }]) },
      findings: { list: vi.fn(async () => findings), setStatus: vi.fn() },
    },
  };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.phone }));

import { FindingsPage } from './FindingsPage';

const original = Element.prototype.scrollIntoView;
const scrollIntoView = vi.fn();

async function openPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/findings']}>
        <FindingsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return (await screen.findByText('Weak TLS')).closest('[role="button"]') as HTMLElement;
}

const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));

describe('FindingsPage', () => {
  beforeEach(() => {
    h.phone = false;
    scrollIntoView.mockClear();
    Element.prototype.scrollIntoView = scrollIntoView;
  });

  afterEach(() => {
    Element.prototype.scrollIntoView = original;
  });

  it.each([
    ['a tap', (row: HTMLElement) => fireEvent.click(row)],
    ['the Enter key', (row: HTMLElement) => fireEvent.keyDown(row, { key: 'Enter' })],
  ])('brings the details into view on a phone after %s', async (_, choose) => {
    h.phone = true;
    const row = await openPage();
    await nextFrame();
    expect(scrollIntoView).not.toHaveBeenCalled();
    choose(row);
    await nextFrame();
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toHaveClass('detail');
    expect(scrollIntoView.mock.contexts[0]).toHaveTextContent('Weak TLS');
  });

  it('does not scroll on a desktop', async () => {
    fireEvent.click(await openPage());
    await nextFrame();
    expect(document.querySelector('.detail')).toHaveTextContent('Weak TLS');
    expect(scrollIntoView).not.toHaveBeenCalled();
  });
});
