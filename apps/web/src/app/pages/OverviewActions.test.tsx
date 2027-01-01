import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient, type SetupStatus } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { OverviewPage } from './OverviewPage';

const AI_KEY = 'Add an AI provider key';
const NGROK = 'Connect ngrok for reverse shells';

function Path() {
  const { pathname, search } = useLocation();
  return <div data-testid="path">{pathname + search}</div>;
}

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <OverviewPage />
        <Path />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

function setup(status: Partial<SetupStatus>) {
  vi.spyOn(h.client.settings, 'setupStatus').mockResolvedValue({
    hasAiKey: false,
    hasNgrok: false,
    dismissed: [],
    ...status,
  });
}

beforeEach(() => {
  h.client = createMockClient();
});

describe('recommended actions', () => {
  it('leaves out the steps that are done in the demo data', async () => {
    show();
    expect(await screen.findByText(NGROK)).toBeInTheDocument();
    expect(screen.queryByText(AI_KEY)).not.toBeInTheDocument();
  });

  it('shows both steps when nothing is set up', async () => {
    setup({});
    show();
    expect(await screen.findByText(AI_KEY)).toBeInTheDocument();
    expect(screen.getByText(NGROK)).toBeInTheDocument();
  });

  it('leaves out a dismissed step', async () => {
    setup({ dismissed: ['ngrok'] });
    show();
    expect(await screen.findByText(AI_KEY)).toBeInTheDocument();
    expect(screen.queryByText(NGROK)).not.toBeInTheDocument();
  });

  it('removes a step on Dismiss, and the card with the last one', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: `Dismiss: ${NGROK}` }));
    await waitFor(() => expect(screen.queryByText(NGROK)).not.toBeInTheDocument());
    expect(screen.queryByText('Recommended actions')).not.toBeInTheDocument();
  });

  it('opens the integrations settings from the ngrok step', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Add ngrok token' }));
    expect(screen.getByTestId('path').textContent).toBe('/settings?tab=integrations');
  });
});
