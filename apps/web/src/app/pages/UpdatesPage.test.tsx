import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { createMockClient, type ApiClient, type UpdateRecord } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { UpdatesPage } from './UpdatesPage';

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.search}</div>;
}

function renderPage(path = '/updates') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route
            path="/updates"
            element={
              <>
                <UpdatesPage />
                <Where />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const card = (title: string) => screen.getByRole('heading', { name: title }).closest('.card') as HTMLElement;

const running = (over: Partial<UpdateRecord> = {}): UpdateRecord => ({
  id: 'upd-00000001',
  fromVersion: '0.3.2',
  toVersion: '0.3.3',
  startedBy: 'admin',
  status: 'running',
  error: null,
  steps: [
    { key: 'pull', label: 'Download the new images', state: 'done' },
    { key: 'migrate', label: 'Apply database changes', state: 'done' },
    { key: 'restart', label: 'Restart REDCELL', state: 'active' },
  ],
  startedAt: new Date().toISOString(),
  finishedAt: null,
  ...over,
});

describe('UpdatesPage', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
    localStorage.removeItem('rc-mock-no-updater');
  });

  it('shows the installed and latest versions and the notes for the new release', async () => {
    renderPage();
    const version = card('Version');
    await within(version).findByText('v0.3.2');
    expect(within(version).getByText('v0.3.3')).toBeInTheDocument();
    expect(within(version).getByText('Update available')).toBeInTheDocument();
    const news = await screen.findByRole('heading', { name: "What's new" });
    const newsCard = news.closest('.card') as HTMLElement;
    expect(within(newsCard).getByText(/an Updates page with release notes/)).toBeInTheDocument();
    expect(await within(newsCard).findByRole('table', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(within(newsCard).queryByText('v0.3.2')).toBeNull();
  });

  it('keeps earlier releases collapsed, opens them into the URL and pages them', async () => {
    renderPage();
    const older = (await screen.findByRole('heading', { name: 'Earlier releases' })).closest('.card') as HTMLElement;
    expect(within(older).queryByText(/start new runs on the session/)).toBeNull();
    fireEvent.click(within(older).getByRole('button', { name: /v0\.3\.2/ }));
    expect(within(older).getByText(/start new runs on the session/)).toBeInTheDocument();
    expect(screen.getByTestId('where').textContent).toContain('open=v0.3.2');
    fireEvent.click(within(older).getByRole('button', { name: /Older/ }));
    expect(screen.getByTestId('where').textContent).toContain('older=2');
    expect(within(older).getByText('Page 2 of 2')).toBeInTheDocument();
  });

  it('restores expanded releases from the URL', async () => {
    renderPage('/updates?open=v0.3.1');
    expect(await screen.findByText(/merge repeated findings/)).toBeInTheDocument();
  });

  it('lists the pre-update checks and asks before starting', async () => {
    const update = vi.spyOn(h.client.system, 'update');
    renderPage();
    const btn = await screen.findByRole('button', { name: 'Update to v0.3.3' });
    expect(screen.getByText('1 run in progress')).toBeInTheDocument();
    expect(screen.getByText('Includes 1 database migration')).toBeInTheDocument();
    await waitFor(() => expect(btn).toBeEnabled());
    fireEvent.click(btn);
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/1 run in progress/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Update anyway' }));
    await waitFor(() => expect(update).toHaveBeenCalledOnce());
    expect(await screen.findByText('Download the new images')).toBeInTheDocument();
  });

  it('shows the manual command when this install cannot update itself', async () => {
    localStorage.setItem('rc-mock-no-updater', '1');
    renderPage();
    expect(await screen.findByText(/REDCELL_COMPOSE_DIR is not set/)).toBeInTheDocument();
    expect(screen.getByText(/docker compose pull/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Update to v0.3.3' })).toBeNull();
  });

  it('follows an update through the API restart and shows the result', async () => {
    const statuses = [
      () => Promise.resolve({ current: '0.3.2', update: running() }),
      () => Promise.reject(Object.assign(new Error('502'), { status: 502 })),
      () =>
        Promise.resolve({
          current: '0.3.3',
          update: running({
            status: 'succeeded',
            finishedAt: new Date().toISOString(),
            steps: running().steps.map((s) => ({ ...s, state: 'done' as const })),
          }),
        }),
    ];
    let call = 0;
    vi.spyOn(h.client.system, 'updateStatus').mockImplementation(() => {
      const next = statuses[Math.min(call, statuses.length - 1)]!;
      call += 1;
      return next();
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Updating to v0.3.3' })).toBeInTheDocument();
    expect(await screen.findByText('Wait for REDCELL to come back', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Updated to v0.3.3' }, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reload page' })).toBeInTheDocument();
  }, 12_000);

  it('shows the error text of a failed update', async () => {
    vi.spyOn(h.client.system, 'updateStatus').mockResolvedValue({
      current: '0.3.2',
      update: running({
        status: 'failed',
        finishedAt: new Date().toISOString(),
        error: 'Apply database changes failed.\nalembic: Can\'t locate revision',
        steps: [
          { key: 'pull', label: 'Download the new images', state: 'done' },
          { key: 'migrate', label: 'Apply database changes', state: 'failed' },
          { key: 'restart', label: 'Restart REDCELL', state: 'pending' },
        ],
      }),
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'The update failed' })).toBeInTheDocument();
    expect(screen.getByText(/Can't locate revision/)).toBeInTheDocument();
  });

  it('lists past updates and shows an error on request', async () => {
    renderPage();
    const hist = card('Update history');
    expect(await within(hist).findByText('Failed')).toBeInTheDocument();
    expect(within(hist).getByText('Updated')).toBeInTheDocument();
    fireEvent.click(within(hist).getByRole('button', { name: 'Show error' }));
    expect(within(hist).getByText(/TLS handshake timeout/)).toBeInTheDocument();
    expect(screen.getByTestId('where').textContent).toContain('error=upd-5e6f7a8b');
  });

  it('shows the Kali image versions separately', async () => {
    renderPage();
    const kali = (await screen.findByRole('heading', { name: 'Kali image' })).closest('.card') as HTMLElement;
    expect(await within(kali).findByText('ghcr.io/martian56/redcell-kali:latest')).toBeInTheDocument();
    expect(within(kali).getByText('Matches')).toBeInTheDocument();
    expect(within(kali).getByText('The latest release expects')).toBeInTheDocument();
    expect(within(kali).getByText('1.4.0')).toBeInTheDocument();
  });

  it('checks for releases on demand', async () => {
    const checkReleases = vi.spyOn(h.client.system, 'checkReleases');
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }));
    await waitFor(() => expect(checkReleases).toHaveBeenCalledOnce());
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('v0.3.3 is available', 'success'));
  });
});
