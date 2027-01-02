import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');

const h = vi.hoisted(() => {
  const settings = {
    llm: { provider: 'openai', model: 'gpt', reasoningEffort: 'medium' },
    execution: { dockerImage: 'kali', mobileDockerImage: 'mobile', learnFromRuns: true },
    scope: { allowPrivateTargets: false, requestsPerSecond: 5 },
    report: { companyName: '', classification: '', contact: '' },
    notifications: { runFinished: true, runFailed: true, criticalFindings: true, reportReady: true, infra: true, operatorQuestions: true, updates: true },
  };
  const mutation = { mutateAsync: async () => undefined, isPending: false };
  const removeKey = { mutateAsync: vi.fn(async (_providerId?: string) => undefined), isPending: false };
  const setNgrok = { mutateAsync: vi.fn(async (_token: string) => undefined), isPending: false };
  const clearNgrok = { mutateAsync: vi.fn(async (_none?: undefined) => undefined), isPending: false };
  return { settings, mutation, removeKey, setNgrok, clearNgrok, keys: [] as unknown[], ngrok: false };
});

vi.mock('@/features/hooks', () => ({
  useSettings: () => ({ data: h.settings }),
  useProviders: () => ({ data: [{ id: 'openai', label: 'OpenAI', models: ['gpt'], needsKey: true }] }),
  useProviderKeys: () => ({ data: h.keys }),
  useCapabilities: () => ({ data: undefined }),
  useNgrokStatus: () => ({ data: { configured: h.ngrok } }),
  useSaveSettings: () => h.mutation,
  useSetProviderKey: () => h.mutation,
  useRemoveProviderKey: () => h.removeKey,
  useSetNgrokToken: () => h.setNgrok,
  useClearNgrokToken: () => h.clearNgrok,
  useModelCatalog: () => ({ data: [] }),
  useModelFacts: (_: string, model: string) => (model === 'gpt' ? undefined : null),
  useReadyProviders: () => [],
  useHelpers: () => ({ data: [] }),
  useEmbeddings: () => ({ data: undefined }),
}));

import { useToasts } from '@/components/ui/toast';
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

describe('SettingsPage settings changed elsewhere', () => {
  it('follows the new values in untouched fields and keeps edits', () => {
    const save = vi.spyOn(h.mutation, 'mutateAsync');
    save.mockClear();
    const original = h.settings;
    const view = renderPage('/settings?tab=execution');
    fireEvent.click(screen.getByRole('switch', { name: 'Learn from runs' }));
    h.settings = {
      ...original,
      llm: { ...original.llm, model: 'newer-model' },
      execution: { ...original.execution, dockerImage: 'newer-image' },
    };
    view.rerender(
      <MemoryRouter initialEntries={['/settings?tab=execution']}>
        <SettingsPage />
        <Where />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(save).toHaveBeenCalledWith({
      ...h.settings,
      execution: { ...h.settings.execution, learnFromRuns: false },
    });
    h.settings = original;
    save.mockRestore();
  });

  it('saves an edited model with the provider it was picked for', () => {
    const save = vi.spyOn(h.mutation, 'mutateAsync');
    save.mockClear();
    const original = h.settings;
    const page = () => (
      <MemoryRouter initialEntries={['/settings']}>
        <SettingsPage />
      </MemoryRouter>
    );
    const view = render(page());
    fireEvent.click(screen.getByText('gpt', { selector: 'button *' }));
    fireEvent.change(screen.getByPlaceholderText('Search models…'), { target: { value: 'text-model' } });
    fireEvent.click(screen.getByRole('button', { name: /Use "text-model"/ }));
    h.settings = { ...original, llm: { provider: 'anthropic', model: 'other', reasoningEffort: 'high' } };
    view.rerender(page());
    fireEvent.click(screen.getAllByRole('button', { name: 'Save' })[0]!);
    expect(save).toHaveBeenCalledWith({
      ...original,
      llm: { provider: 'openai', model: 'text-model', reasoningEffort: 'high' },
    });
    h.settings = original;
    save.mockRestore();
  });

  it('does not treat values saved before a refetch as edits afterwards', async () => {
    const original = h.settings;
    let finish = () => {};
    const save = vi.spyOn(h.mutation, 'mutateAsync').mockImplementation(
      () => new Promise<undefined>((resolve) => { finish = () => resolve(undefined); }),
    );
    const page = () => (
      <MemoryRouter initialEntries={['/settings?tab=execution']}>
        <SettingsPage />
      </MemoryRouter>
    );
    const view = render(page());
    const serve = (dockerImage: string) => {
      h.settings = { ...original, execution: { ...original.execution, dockerImage } };
      view.rerender(page());
    };
    fireEvent.click(screen.getByRole('switch', { name: 'Learn from runs' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    serve('during-save');
    await act(async () => finish());
    serve('after-save');
    serve('latest');
    save.mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ execution: expect.objectContaining({ dockerImage: 'latest' }) as unknown }),
    );
    await act(async () => finish());
    h.settings = original;
    save.mockRestore();
  });

  it('keeps an edit to a field the server had not sent', () => {
    const save = vi.spyOn(h.mutation, 'mutateAsync');
    save.mockClear();
    const original = h.settings;
    const { contact: _, ...report } = original.report;
    h.settings = { ...original, report: report as typeof original.report };
    const page = () => (
      <MemoryRouter initialEntries={['/settings?tab=branding']}>
        <SettingsPage />
      </MemoryRouter>
    );
    const view = render(page());
    fireEvent.change(screen.getByPlaceholderText(/Security Team/), { target: { value: 'me' } });
    h.settings = { ...h.settings, report: { ...h.settings.report, companyName: 'newer' } };
    view.rerender(page());
    fireEvent.click(screen.getByRole('button', { name: 'Save branding' }));
    expect(save).toHaveBeenCalledWith(
      expect.objectContaining({ report: expect.objectContaining({ companyName: 'newer', contact: 'me' }) as unknown }),
    );
    h.settings = original;
    save.mockRestore();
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
    {
      what: 'a provider key', url: '/settings', says: 'Remove the saved key for OpenAI?',
      call: h.removeKey.mutateAsync, args: ['openai'], other: h.clearNgrok.mutateAsync,
    },
    {
      what: 'the ngrok token', url: '/settings?tab=integrations', says: 'Remove the saved ngrok token?',
      call: h.clearNgrok.mutateAsync, args: [], other: h.removeKey.mutateAsync,
    },
  ])('asks before removing $what', async ({ url, says, call, args, other }) => {
    h.keys = [{ providerId: 'openai', hasKey: true }];
    h.ngrok = true;
    call.mockClear();
    other.mockClear();
    renderPage(url);
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent(says);
    expect(call).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    });
    expect(call.mock.calls).toEqual([args]);
    expect(other).not.toHaveBeenCalled();
  });

  it('shows an unreadable provider key as unreadable instead of saved', () => {
    h.keys = [{ providerId: 'openai', hasKey: false, unreadable: true }];
    renderPage('/settings');
    expect(screen.getByText('Key unreadable')).toBeInTheDocument();
    expect(screen.queryByText('Key set')).not.toBeInTheDocument();
    expect(screen.queryByText('No key')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Replace' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove' })).toBeInTheDocument();
  });
});

describe('SettingsPage unsaved changes', () => {
  it('counts a typed setting as unsaved only until it is saved', async () => {
    renderPage('/settings?tab=execution');
    const image = screen.getByDisplayValue('kali');
    const page = image.closest('[data-unsaved]');
    expect(page).toHaveAttribute('data-unsaved', 'false');
    fireEvent.change(image, { target: { value: 'kali:dev' } });
    expect(page).toHaveAttribute('data-unsaved', 'true');
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    });
    expect(page).toHaveAttribute('data-unsaved', 'false');
  });
});

describe('SettingsPage unsaved ngrok token', () => {
  it('stays unsaved after the tab was left and opened again', () => {
    renderPage('/settings?tab=integrations');
    fireEvent.change(screen.getByPlaceholderText('2a…'), { target: { value: 'token' } });
    fireEvent.click(tab('Execution'));
    fireEvent.click(tab('Integrations'));
    const field = screen.getByPlaceholderText('2a…');
    expect(field).toHaveValue('token');
    expect(field.closest('[data-unsaved]')).toHaveAttribute('data-unsaved', 'true');
  });
});

describe('SettingsPage phone layout', () => {
  it('wraps the subnav, shrinks grid columns to fit, and wraps form rows on a phone', () => {
    const style = document.createElement('style');
    style.textContent = mobileCss;
    document.head.appendChild(style);
    document.documentElement.classList.add('rc-phone');
    try {
      const { container } = renderPage('/settings?tab=execution');
      const settings = container.querySelector('.settings') as HTMLElement;
      const subnav = container.querySelector('.subnav') as HTMLElement;
      const contentCol = settings.children[1] as HTMLElement;
      const formrow = container.querySelector('.formrow') as HTMLElement;
      expect(getComputedStyle(settings).gridTemplateColumns).toBe('1fr');
      expect(getComputedStyle(contentCol).minWidth).toBe('0px');
      expect(getComputedStyle(subnav).flexWrap).toBe('wrap');
      expect(getComputedStyle(formrow).flexWrap).toBe('wrap');
    } finally {
      document.documentElement.classList.remove('rc-phone');
      style.remove();
    }
  });
});

describe('SettingsPage accessible tab and effort states', () => {
  it('marks the active section tab and reasoning effort choice with aria-pressed', () => {
    renderPage('/settings?tab=providers');
    expect(tab('Providers & keys')).toHaveAttribute('aria-pressed', 'true');
    expect(tab('Execution')).toHaveAttribute('aria-pressed', 'false');

    const medium = screen.getByRole('button', { name: 'Medium' });
    const high = screen.getByRole('button', { name: 'High' });
    expect(medium).toHaveAttribute('aria-pressed', 'true');
    expect(high).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(high);
    expect(medium).toHaveAttribute('aria-pressed', 'false');
    expect(high).toHaveAttribute('aria-pressed', 'true');

    fireEvent.click(tab('Execution'));
    expect(tab('Providers & keys')).toHaveAttribute('aria-pressed', 'false');
    expect(tab('Execution')).toHaveAttribute('aria-pressed', 'true');
  });
});

describe('SettingsPage browser notifications', () => {
  it('shows enable button when permission is default and calls requestNotifyPermission on click', async () => {
    const requestPermission = vi.fn(async () => 'granted' as NotificationPermission);
    vi.stubGlobal('Notification', { permission: 'default', requestPermission });
    try {
      renderPage('/settings?tab=notifications');
      const btn = screen.getByRole('button', { name: 'Enable browser notifications' });
      expect(btn).toHaveClass('phone:min-h-[var(--rc-tap-min)]!');
      await act(async () => {
        fireEvent.click(btn);
      });
      expect(requestPermission).toHaveBeenCalledTimes(1);
      expect(screen.getByText('Enabled')).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('shows blocked message when browser denies notifications', () => {
    vi.stubGlobal('Notification', { permission: 'denied', requestPermission: vi.fn() });
    try {
      renderPage('/settings?tab=notifications');
      expect(screen.getByText(/Blocked by this browser/i)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Enable browser notifications' })).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('refreshes permission state on focus and tab re-entry when changed externally', () => {
    const notif = { permission: 'denied' as NotificationPermission, requestPermission: vi.fn() };
    vi.stubGlobal('Notification', notif);
    try {
      renderPage('/settings?tab=notifications');
      expect(screen.getByText(/Blocked by this browser/i)).toBeInTheDocument();

      notif.permission = 'default';
      fireEvent(window, new Event('focus'));
      expect(screen.getByRole('button', { name: 'Enable browser notifications' })).toBeInTheDocument();

      fireEvent.click(tab('Execution'));
      notif.permission = 'granted';
      fireEvent.click(tab('Notifications'));
      expect(screen.getByText('Enabled')).toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe('SettingsPage ngrok token save errors', () => {
  const submit = async (err: unknown) => {
    useToasts.setState({ toasts: [] });
    h.setNgrok.mutateAsync.mockRejectedValueOnce(err);
    renderPage('/settings?tab=integrations');
    fireEvent.change(screen.getByPlaceholderText('2a…'), { target: { value: 'tok-test' } });
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Save token' }));
    });
    return useToasts.getState().toasts.at(-1);
  };

  it('blames the token when the API returns 422', async () => {
    const t = await submit(Object.assign(new Error('422'), { status: 422 }));
    expect(t?.title).toBe('That does not look like an ngrok auth token');
    expect(t?.tone).toBe('error');
  });

  it('does not blame the token on a network error', async () => {
    const t = await submit(new TypeError('Failed to fetch'));
    expect(t?.title).toBe('Could not save the ngrok token');
    expect(t?.tone).toBe('error');
  });

  it('shows the server detail on other HTTP errors', async () => {
    const t = await submit(Object.assign(new Error('500'), { status: 500, detail: 'Database unavailable' }));
    expect(t?.title).toBe('Database unavailable');
    expect(t?.tone).toBe('error');
  });
});
