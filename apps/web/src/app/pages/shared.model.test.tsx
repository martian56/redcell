import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { AvailableModel, Session, Settings, SetupStatus } from '@redcell/api-client';

const h = vi.hoisted(() => ({
  listSessions: vi.fn<() => Promise<Session[]>>(),
  getSettings: vi.fn<() => Promise<Settings>>(),
  modelCatalog: vi.fn<() => Promise<AvailableModel[]>>(),
  setupStatus: vi.fn<() => Promise<SetupStatus>>(),
}));

vi.mock('@/lib/api', () => ({
  useApi: () => ({
    sessions: {
      list: () => h.listSessions(),
      update: vi.fn(),
      remove: vi.fn(),
    },
    settings: {
      get: () => h.getSettings(),
      modelCatalog: () => h.modelCatalog(),
      setupStatus: () => h.setupStatus(),
      dismissSetupAction: vi.fn(),
    },
  }),
}));

import { OverviewPage } from './OverviewPage';
import { SessionsPage } from './SessionsPage';
import { SessionRow } from './shared';

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeSettings(provider: string, model: string): Settings {
  return {
    llm: { provider, model, apiKey: '', reasoningEffort: 'medium' },
    execution: {
      backend: 'local-docker',
      dockerImage: 'kali',
      mobileDockerImage: 'mobile',
      learnFromRuns: true,
    },
    scope: { allowPrivateTargets: false, requestsPerSecond: 5 },
    proxy: { enabled: false, rotation: 'off' },
    report: { companyName: '', classification: '' },
    notifications: {
      runFinished: true,
      runFailed: true,
      criticalFindings: true,
      reportReady: true,
      infra: true,
      operatorQuestions: true,
      updates: true,
    },
  };
}

function makeSession(overrides: Partial<Session> & { id: string; name: string }): Session {
  return {
    client: '',
    kind: 'network',
    scope: [],
    targets: [],
    exclusions: [],
    status: 'active',
    createdAt: '2026-12-01T09:00:00Z',
    noiseProfile: 'balanced',
    interceptionMode: 'autonomous',
    findingsCount: 0,
    severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    servers: [],
    ...overrides,
  };
}

const CATALOG: AvailableModel[] = [
  {
    provider: 'openrouter',
    providerLabel: 'OpenRouter',
    model: 'z-ai/glm-5.3',
    inputPrice: 0.55,
    outputPrice: 1.4,
    context: 1000000,
  },
  {
    provider: 'anthropic',
    providerLabel: 'Anthropic',
    model: 'claude-opus-5-5',
    inputPrice: 5,
    outputPrice: 25,
    context: 1000000,
  },
];

function renderWithQuery(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function modelCellOf(sessionName: string): HTMLElement {
  const row = screen.getByText(sessionName).closest('tr');
  if (!row) throw new Error(`Missing row for ${sessionName}`);
  const cell = row.querySelector('td[data-label="Model"]');
  if (!cell) throw new Error(`Missing Model cell for ${sessionName}`);
  return cell as HTMLElement;
}

afterEach(() => {
  h.listSessions.mockReset();
  h.getSettings.mockReset();
  h.modelCatalog.mockReset();
  h.setupStatus.mockReset();
});

describe('SessionRow model column', () => {
  it('shows the default model marked as default when a session has no model set', async () => {
    h.getSettings.mockResolvedValueOnce(makeSettings('openrouter', 'z-ai/glm-5.3'));
    h.modelCatalog.mockResolvedValueOnce(CATALOG);

    const session = makeSession({ id: 'ses-pub', name: 'Publisher', model: null as unknown as undefined });
    renderWithQuery(
      <table>
        <tbody>
          <SessionRow s={session} onOpen={vi.fn()} />
        </tbody>
      </table>,
    );

    const cell = modelCellOf('Publisher');
    expect(await within(cell).findByText('z-ai/glm-5.3')).toBeInTheDocument();
    expect(within(cell).getByText('(default)')).toBeInTheDocument();
    expect(await within(cell).findByText('$0.55 in, $1.40 out, 1M context')).toBeInTheDocument();
  });

  it('shows an explicit session model without marking it as default', async () => {
    h.getSettings.mockResolvedValueOnce(makeSettings('openrouter', 'z-ai/glm-5.3'));
    h.modelCatalog.mockResolvedValueOnce(CATALOG);

    const session = makeSession({
      id: 'ses-custom',
      name: 'Custom run',
      provider: 'anthropic',
      model: 'claude-opus-5-5',
    });
    renderWithQuery(
      <table>
        <tbody>
          <SessionRow s={session} onOpen={vi.fn()} />
        </tbody>
      </table>,
    );

    const cell = modelCellOf('Custom run');
    expect(within(cell).getByText('claude-opus-5-5')).toBeInTheDocument();
    expect(within(cell).queryByText('(default)')).toBeNull();
    expect(await within(cell).findByText('$5.00 in, $25 out, 1M context')).toBeInTheDocument();
  });

  it('does not mark an explicitly chosen model as default even when it matches settings', async () => {
    h.getSettings.mockResolvedValueOnce(makeSettings('openrouter', 'z-ai/glm-5.3'));
    h.modelCatalog.mockResolvedValueOnce(CATALOG);

    const session = makeSession({
      id: 'ses-same',
      name: 'Pinned default',
      provider: 'openrouter',
      model: 'z-ai/glm-5.3',
    });
    renderWithQuery(
      <table>
        <tbody>
          <SessionRow s={session} onOpen={vi.fn()} />
        </tbody>
      </table>,
    );

    const cell = modelCellOf('Pinned default');
    expect(within(cell).getByText('z-ai/glm-5.3')).toBeInTheDocument();
    expect(await within(cell).findByText('$0.55 in, $1.40 out, 1M context')).toBeInTheDocument();
    expect(within(cell).queryByText('(default)')).toBeNull();
  });

  it('shows a dash when no default model is configured', async () => {
    h.getSettings.mockResolvedValueOnce(makeSettings('', ''));
    h.modelCatalog.mockResolvedValueOnce(CATALOG);

    const session = makeSession({ id: 'ses-empty', name: 'No default' });
    renderWithQuery(
      <table>
        <tbody>
          <SessionRow s={session} onOpen={vi.fn()} />
        </tbody>
      </table>,
    );

    const cell = modelCellOf('No default');
    expect(await within(cell).findByText('-')).toBeInTheDocument();
    expect(within(cell).queryByText('(default)')).toBeNull();
  });

  it('falls back to a dash if loading settings fails', async () => {
    const failed = deferred<Settings>();
    h.getSettings.mockReturnValueOnce(failed.promise);
    h.modelCatalog.mockResolvedValueOnce(CATALOG);

    const session = makeSession({ id: 'ses-err', name: 'Settings down' });
    renderWithQuery(
      <table>
        <tbody>
          <SessionRow s={session} onOpen={vi.fn()} />
        </tbody>
      </table>,
    );

    const cell = modelCellOf('Settings down');
    expect(cell.textContent).toBe('');

    await act(async () => {
      failed.reject(new Error('503'));
      await failed.promise.catch(() => undefined);
    });

    expect(await within(cell).findByText('-')).toBeInTheDocument();
    expect(within(cell).queryByText('(default)')).toBeNull();
  });
});

describe.each([
  { name: 'OverviewPage', renderPage: () => <OverviewPage /> },
  { name: 'SessionsPage', renderPage: () => <SessionsPage /> },
])('$name cold load model column', ({ renderPage }) => {
  it('avoids flashing price unknown while loading and shows the default model once loaded', async () => {
    const pendingSettings = deferred<Settings>();
    const pendingCatalog = deferred<AvailableModel[]>();
    const sessions: Session[] = [
      makeSession({ id: 'ses-pub', name: 'Publisher', createdAt: '2026-12-01T10:00:00Z' }),
      makeSession({
        id: 'ses-exp',
        name: 'Explicit',
        provider: 'anthropic',
        model: 'claude-opus-5-5',
        createdAt: '2026-12-01T09:00:00Z',
      }),
    ];

    h.listSessions.mockResolvedValueOnce(sessions);
    h.setupStatus.mockResolvedValueOnce({ hasAiKey: true, hasNgrok: true, dismissed: [] });
    h.getSettings.mockReturnValueOnce(pendingSettings.promise);
    h.modelCatalog.mockReturnValueOnce(pendingCatalog.promise);

    renderWithQuery(renderPage());

    await screen.findByText('Publisher');
    const pubCell = modelCellOf('Publisher');
    const expCell = modelCellOf('Explicit');

    expect(pubCell.textContent).toBe('');
    expect(within(expCell).getByText('claude-opus-5-5')).toBeInTheDocument();
    expect(within(expCell).queryByText(/price unknown/i)).toBeNull();
    expect(screen.queryByText(/price unknown/i)).toBeNull();

    await act(async () => {
      pendingSettings.resolve(makeSettings('openrouter', 'z-ai/glm-5.3'));
      await pendingSettings.promise;
    });

    await waitFor(() => expect(within(pubCell).getByText('z-ai/glm-5.3')).toBeInTheDocument());
    expect(within(pubCell).getByText('(default)')).toBeInTheDocument();
    expect(within(pubCell).queryByText(/price unknown/i)).toBeNull();
    expect(within(expCell).queryByText(/price unknown/i)).toBeNull();

    await act(async () => {
      pendingCatalog.resolve(CATALOG);
      await pendingCatalog.promise;
    });

    expect(await within(pubCell).findByText('$0.55 in, $1.40 out, 1M context')).toBeInTheDocument();
    expect(await within(expCell).findByText('$5.00 in, $25 out, 1M context')).toBeInTheDocument();
  });
});
