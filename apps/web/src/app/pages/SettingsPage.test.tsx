import { describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';

const h = vi.hoisted(() => {
  const settings = {
    llm: { provider: 'openai', model: 'gpt', reasoningEffort: 'medium' },
    execution: { dockerImage: 'kali', mobileDockerImage: 'mobile', learnFromRuns: true },
    scope: { allowPrivateTargets: false, requestsPerSecond: 5 },
    report: { companyName: '', classification: '', contact: '' },
    notifications: { runFinished: true, runFailed: true, criticalFindings: true, reportReady: true, infra: true, operatorQuestions: true, updates: true },
  };
  const mutation = { mutateAsync: async () => undefined, isPending: false };
  const removal = { mutateAsync: vi.fn(async () => undefined), isPending: false };
  return { settings, mutation, removal, keys: [] as unknown[], ngrok: false };
});

vi.mock('@/features/hooks', () => ({
  useSettings: () => ({ data: h.settings }),
  useProviders: () => ({ data: [{ id: 'openai', label: 'OpenAI', models: ['gpt'] }] }),
  useProviderKeys: () => ({ data: h.keys }),
  useCapabilities: () => ({ data: undefined }),
  useNgrokStatus: () => ({ data: { configured: h.ngrok } }),
  useSaveSettings: () => h.mutation,
  useSetProviderKey: () => h.mutation,
  useRemoveProviderKey: () => h.removal,
  useSetNgrokToken: () => h.mutation,
  useClearNgrokToken: () => h.removal,
  useModelCatalog: () => ({ data: [] }),
  useModelFacts: (_: string, model: string) => (model === 'gpt' ? undefined : null),
  useReadyProviders: () => [],
  useHelpers: () => ({ data: [] }),
  useEmbeddings: () => ({ data: undefined }),
}));

import { SettingsPage } from './SettingsPage';

let goBack: () => void = () => {};

function Where() {
  const location = useLocation();
  const navigate = useNavigate();
  goBack = () => navigate(-1);
  return <div data-testid="where">{location.pathname + location.search}</div>;
}

function renderPage(url = '/settings') {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <SettingsPage />
      <Where />
    </MemoryRouter>,
  );
}

const tab = (name: string) => screen.getByRole('button', { name });
const where = () => screen.getByTestId('where').textContent;

describe('SettingsPage default model', () => {
  it('takes a typed model id, saves it and shows it when opened again', () => {
    const save = vi.spyOn(h.mutation, 'mutateAsync');
    const { unmount } = renderPage();
    fireEvent.click(screen.getByText('gpt', { selector: 'button *' }));
    fireEvent.change(screen.getByPlaceholderText('Search models…'), { target: { value: 'text-model' } });
    fireEvent.click(screen.getByRole('button', { name: /Use "text-model"/ }));
    expect(screen.getByText('Not in the catalog. Price and context size are unknown.')).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: 'Save' })[0]!);
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ llm: expect.objectContaining({ provider: 'openai', model: 'text-model' }) as unknown }),
    );
    save.mockRestore();
    unmount();
    const before = h.settings.llm.model;
    h.settings.llm.model = 'text-model';
    renderPage();
    expect(screen.getByText('text-model', { selector: 'button *' })).toBeInTheDocument();
    h.settings.llm.model = before;
  });
});

describe('SettingsPage tabs', () => {
  it('opens Providers when the URL names no tab or an unknown one', () => {
    const { unmount } = renderPage();
    expect(tab('Providers & keys')).toHaveClass('on');
    expect(screen.getByRole('heading', { name: 'Default model' })).toBeInTheDocument();
    unmount();
    renderPage('/settings?tab=nonsense');
    expect(tab('Providers & keys')).toHaveClass('on');
  });

  it('opens the tab named in the URL', () => {
    renderPage('/settings?tab=execution');
    expect(tab('Execution')).toHaveClass('on');
    expect(tab('Providers & keys')).not.toHaveClass('on');
    expect(screen.getByRole('heading', { name: 'Execution' })).toBeInTheDocument();
  });

  it('turns learning from runs off and saves it', () => {
    const save = vi.spyOn(h.mutation, 'mutateAsync');
    renderPage('/settings?tab=execution');
    const toggle = screen.getByRole('switch', { name: 'Learn from runs' });
    expect(toggle).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ execution: expect.objectContaining({ learnFromRuns: false }) as unknown }),
    );
    save.mockRestore();
  });

  it('writes the tab into the URL on click and leaves the default out', () => {
    renderPage();
    fireEvent.click(tab('Scope guardrails'));
    expect(where()).toBe('/settings?tab=scope');
    expect(screen.getByRole('heading', { name: 'Scope guardrails' })).toBeInTheDocument();
    fireEvent.click(tab('Providers & keys'));
    expect(where()).toBe('/settings');
  });

  it('returns to the previous tab with Back', () => {
    renderPage('/settings?tab=notifications');
    fireEvent.click(tab('Integrations'));
    expect(where()).toBe('/settings?tab=integrations');
    expect(tab('Integrations')).toHaveClass('on');
    act(() => goBack());
    expect(where()).toBe('/settings?tab=notifications');
    expect(tab('Notifications')).toHaveClass('on');
    expect(screen.getByRole('heading', { name: 'Notifications' })).toBeInTheDocument();
  });
});

describe('removing saved credentials', () => {
  it.each([
    ['a provider key', '/settings', 'Remove the saved key for OpenAI?'],
    ['the ngrok token', '/settings?tab=integrations', 'Remove the saved ngrok token?'],
  ])('asks before removing %s', async (_what, url, says) => {
    h.keys = [{ providerId: 'openai', hasKey: true }];
    h.ngrok = true;
    h.removal.mutateAsync.mockClear();
    renderPage(url);
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent(says);
    expect(h.removal.mutateAsync).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    });
    expect(h.removal.mutateAsync).toHaveBeenCalledTimes(1);
  });
});
