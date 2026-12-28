import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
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

  it('shows a skipped file refresh without calling the update failed', async () => {
    vi.spyOn(h.client.system, 'updateStatus').mockResolvedValue({
      current: '0.3.3',
      update: running({
        status: 'succeeded',
        finishedAt: new Date().toISOString(),
        steps: [
          { key: 'files', label: 'Refresh the install files', state: 'skipped' },
          ...running().steps.map((s) => ({ ...s, state: 'done' as const })),
        ],
      }),
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Updated to v0.3.3' })).toBeInTheDocument();
    const step = screen.getByText('Refresh the install files').closest('.updstep') as HTMLElement;
    expect(within(step).getByText('Skipped')).toBeInTheDocument();
    expect(screen.getAllByText('Skipped')).toHaveLength(1);
    expect(screen.getByText(/used the files already on the server/)).toBeInTheDocument();
  });

  it('does not announce an earlier finished update as the result of a new one', async () => {
    const earlier = running({ id: 'upd-0000000e', status: 'failed', error: 'old failure', finishedAt: new Date().toISOString() });
    const fresh = running({ id: 'upd-0000000f' });
    let started = false;
    vi.spyOn(h.client.system, 'updateStatus').mockImplementation(async () => ({
      current: '0.3.2',
      update: started ? fresh : earlier,
    }));
    vi.spyOn(h.client.system, 'update').mockImplementation(async () => {
      started = true;
      return { started: true, id: fresh.id, detail: 'ok' };
    });
    vi.spyOn(h.client.system, 'updateChecks').mockResolvedValue({
      canUpdate: true,
      selfUpdate: true,
      reason: '',
      manualCommand: '',
      target: 'v0.3.3',
      checks: [],
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'The update failed' })).toBeInTheDocument();
    const btn = await screen.findByRole('button', { name: 'Update to v0.3.3' });
    fireEvent.click(btn);
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Start update' }));
    expect(await screen.findByRole('heading', { name: 'Updating to v0.3.3' })).toBeInTheDocument();
    expect(h.toast).not.toHaveBeenCalled();
  });

  it('marks an update it could not fully confirm', async () => {
    vi.spyOn(h.client.system, 'updateStatus').mockResolvedValue({
      current: '0.3.3',
      update: running({
        status: 'unconfirmed',
        finishedAt: new Date().toISOString(),
        error: 'The API now runs 0.3.3, but the worker and web could not be confirmed.',
        steps: running().steps.map((s) => ({ ...s, state: 'pending' as const })),
      }),
    });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Updated to v0.3.3, not fully confirmed' })).toBeInTheDocument();
    expect(screen.getByText(/could not be confirmed/)).toBeInTheDocument();
  });

  it('keeps asking for the update status after a failed first request', async () => {
    vi.spyOn(h.client.system, 'updateStatus')
      .mockRejectedValueOnce(Object.assign(new Error('502'), { status: 502 }))
      .mockResolvedValue({ current: '0.3.2', update: running() });
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Updating to v0.3.3' }, { timeout: 7000 })).toBeInTheDocument();
  }, 12_000);

  it('offers a retry when the update checks fail to load', async () => {
    const checks = vi.spyOn(h.client.system, 'updateChecks').mockRejectedValueOnce(new Error('500'));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(checks).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('button', { name: 'Update to v0.3.3' })).toBeInTheDocument();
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

  it('shows the mobile image and how to pull the version this release expects', async () => {
    const info = await h.client.system.mobile();
    vi.spyOn(h.client.system, 'mobile').mockResolvedValue({ ...info, expected: '1.2.0', differs: true });
    renderPage();
    const mobile = (await screen.findByRole('heading', { name: 'Mobile image' })).closest('.card') as HTMLElement;
    expect(await within(mobile).findByText('ghcr.io/martian56/redcell-mobile:latest')).toBeInTheDocument();
    expect(within(mobile).getByText('Different version')).toBeInTheDocument();
    expect(within(mobile).getByText('1.1.0')).toBeInTheDocument();
    expect(within(mobile).getByText('1.2.0')).toBeInTheDocument();
    expect(
      await within(mobile).findByText('docker pull ghcr.io/martian56/redcell-mobile:latest', {}, { timeout: 4000 }),
    ).toBeInTheDocument();
  });

  it('keeps the image cards on the page while they load', async () => {
    vi.spyOn(h.client.system, 'kali').mockReturnValue(new Promise(() => {}));
    vi.spyOn(h.client.system, 'mobile').mockReturnValue(new Promise(() => {}));
    renderPage();
    for (const name of ['Kali image', 'Mobile image']) {
      const card = (await screen.findByRole('heading', { name })).closest('.card') as HTMLElement;
      expect(within(card).getByText('Loading…')).toBeInTheDocument();
    }
  });

  it('says when an image could not be checked and tries again', async () => {
    const info = await h.client.system.mobile();
    vi.spyOn(h.client.system, 'mobile').mockRejectedValueOnce(new Error('offline')).mockResolvedValue(info);
    renderPage();
    const mobile = (await screen.findByRole('heading', { name: 'Mobile image' })).closest('.card') as HTMLElement;
    expect(await within(mobile).findByText(/the mobile image status/)).toBeInTheDocument();
    fireEvent.click(within(mobile).getByRole('button'));
    expect(await within(mobile).findByText('ghcr.io/martian56/redcell-mobile:latest')).toBeInTheDocument();
  });

  it('checks for releases on demand', async () => {
    const checkReleases = vi.spyOn(h.client.system, 'checkReleases');
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }));
    await waitFor(() => expect(checkReleases).toHaveBeenCalledOnce());
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('v0.3.3 is available', 'success'));
  });

  it('keeps the Heads up check badge on one line without shrinking', async () => {
    renderPage();
    const badges = await screen.findAllByText('Heads up');
    expect(badges.length).toBeGreaterThan(0);
    for (const badge of badges) {
      expect(badge).toHaveClass('badge', 'warn');
      expect(badge.closest('.formrow')).not.toBeNull();
    }

    const css = readFileSync(resolve(import.meta.dirname, '../../styles/design.css'), 'utf8');
    const badgeRule = css.match(/\.badge\s*\{([^}]*)\}/)?.[1] ?? '';
    expect(badgeRule).toMatch(/\bflex:\s*none\b|\bflex-shrink:\s*0\b/);
    expect(badgeRule).toMatch(/\bwhite-space:\s*nowrap\b/);
  });
});
