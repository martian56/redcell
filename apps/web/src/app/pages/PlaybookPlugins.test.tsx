import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';
import type { Plugin, PluginEntry, PluginInput, PluginPreview, PluginSkillPreview, PluginUpdateResult, Skill } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const plugin: Plugin = {
    id: 'plg-1', name: 'lab-skills', description: 'Lab playbooks.', version: '1.0.0', source: 'acme/lab-skills', entry: '',
    commit: 'a'.repeat(40), author: '', license: '', homepage: '', enabled: false, updatable: true, skillCount: 2,
    installedAt: '', updatedAt: '',
  };
  const skill = (name: string, over: Partial<PluginSkillPreview> = {}): PluginSkillPreview => ({
    name, path: `skills/${name}/SKILL.md`, kind: 'skill', description: `About ${name}.`, size: 2048, valid: true, collides: false,
    reason: null, extraFiles: 0, body: `---\nname: ${name}\n---\n<!-- raw ${name} -->`, ...over,
  });
  const preview: PluginPreview = {
    name: 'lab-skills', description: 'Lab playbooks.', version: '1.0.0', author: 'Lab team', license: 'MIT', homepage: '',
    source: 'acme/lab-skills', commit: 'a'.repeat(40), installedId: null,
    format: 'REDCELL plugin', entry: '', entries: [], leftOut: [],
    skills: [
      skill('graphql-notes', { extraFiles: 3 }),
      skill('jwt-notes'),
      skill('sqli', { collides: true, reason: 'a built-in playbook already has this name' }),
      skill('broken', { valid: false, reason: 'frontmatter is missing a description', body: '' }),
    ],
  };
  const entry = (name: string, over: Partial<PluginEntry> = {}): PluginEntry => ({
    name, description: `About ${name}.`, source: '', folder: '', note: '', ...over,
  });
  const entries = [
    entry('web-kit'), entry('net-kit'), entry('far-kit', { source: 'other/far@v2', folder: './kits/far' }),
    entry('odd-kit', { note: 'not kept in a GitHub repository, so it cannot be previewed here' }),
  ];
  const market: PluginPreview = { ...preview, name: 'lab-market', format: 'Codex marketplace', entries, skills: [] };
  const picked: PluginPreview = {
    ...preview, name: 'web-kit', format: 'Codex plugin', entry: 'web-kit', entries,
    leftOut: [{ kind: 'hooks', count: 3 }, { kind: 'mcp', count: 2 }, { kind: 'scripts', count: 1 }],
    skills: [skill('graphql-notes'), skill('triage', { kind: 'command', path: 'commands/triage.md' })],
  };
  const update: PluginUpdateResult = {
    applied: false, currentCommit: 'a'.repeat(40), commit: 'b'.repeat(40), version: '2.0.0',
    added: [skill('saml-notes')], available: [skill('old-choice')],
    changed: [{ name: 'jwt-notes', description: 'About jwt.', enabled: true, body: 'Fresh words', currentBody: 'Stale words' }],
    removed: ['gone-notes'], kept: [{ name: 'mine', reason: 'you edited this skill, so your version stays' }],
    skipped: [], plugin: { ...plugin, skills: [] },
  };
  const state: { plugins: Plugin[]; skills: Skill[] } = { plugins: [], skills: [] };
  const api = {
    skills: {
      list: vi.fn(async () => state.skills),
      get: vi.fn(async () => ({ ...state.skills[0]!, tools: [], publicTargetsOnly: false, body: 'x' })),
    },
    plugins: {
      list: vi.fn(async () => state.plugins),
      preview: vi.fn(async (_input?: PluginInput) => preview),
      install: vi.fn(async () => ({ plugin: { ...plugin, skills: [] }, installed: ['graphql-notes'], skipped: [] })),
      setEnabled: vi.fn(async () => ({ ...plugin, enabled: true, skills: [] })),
      update: vi.fn(async () => update),
      remove: vi.fn(async () => undefined),
    },
  };
  return { plugin, preview, market, picked, state, api, toast: vi.fn() };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { PlaybooksPage } from './PlaybooksPage';

function Where() {
  const navigate = useNavigate();
  return (
    <>
      <output data-testid="url">{useLocation().search}</output>
      <button type="button" onClick={() => navigate(-1)}>
        Browser back
      </button>
    </>
  );
}

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <PlaybooksPage />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const url = () => new URLSearchParams(screen.getByTestId('url').textContent ?? '');

describe('plugins on the playbooks page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    h.state.plugins = [h.plugin];
    h.state.skills = [];
  });

  it('opens from the tab and lists what is installed', async () => {
    renderAt('/playbooks');
    fireEvent.click(screen.getByRole('button', { name: 'Plugins' }));
    expect(await screen.findByText('lab-skills')).toBeInTheDocument();
    expect(url().get('tab')).toBe('plugins');
    expect(screen.getByText('acme/lab-skills')).toBeInTheDocument();
    expect(screen.getByText(/Turn it on to let the agent use/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('switch', { name: 'lab-skills' }));
    await waitFor(() => expect(h.api.plugins.setEnabled).toHaveBeenCalledWith('plg-1', true));
  });

  it('previews the suggested repository and installs the chosen playbooks', async () => {
    renderAt('/playbooks?tab=plugins');
    fireEvent.click(screen.getByRole('button', { name: 'Add plugin' }));
    expect(screen.getByLabelText('GitHub repository')).toHaveValue('martian56/redcell-skills');
    expect(h.api.plugins.preview).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    const first = await screen.findByRole('checkbox', { name: 'graphql-notes' });
    expect(url().get('source')).toBe('martian56/redcell-skills');
    expect(first).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByText(/3 extra files not imported/)).toBeInTheDocument();
    for (const name of ['sqli', 'broken']) {
      expect(screen.getByRole('checkbox', { name })).toBeDisabled();
      expect(screen.getByRole('checkbox', { name })).toHaveAttribute('aria-checked', 'false');
    }
    expect(screen.getByText('A built-in playbook already has this name')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'jwt-notes' }));
    fireEvent.click(screen.getByRole('button', { name: 'Install 1 playbook' }));
    await waitFor(() =>
      expect(h.api.plugins.install).toHaveBeenCalledWith({ source: 'martian56/redcell-skills' }, 'a'.repeat(40), ['graphql-notes']),
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(url().toString()).toBe('tab=plugins');
  });

  it('comes back to the preview after a refresh and shows the raw text', async () => {
    renderAt('/playbooks?tab=plugins&add=1&source=acme%2Flab-skills');
    fireEvent.click(await screen.findByRole('button', { name: 'Read graphql-notes' }));
    expect(screen.getByText(/<!-- raw graphql-notes -->/)).toBeInTheDocument();
    expect(url().get('skill')).toBe('skills/graphql-notes/SKILL.md');
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(await screen.findByRole('button', { name: 'Install 2 playbooks' })).toBeInTheDocument();
    expect(h.api.plugins.preview).toHaveBeenCalledTimes(1);
  });

  it('shows why a repository could not be read', async () => {
    h.api.plugins.preview.mockRejectedValueOnce(Object.assign(new Error('404'), { status: 404, detail: 'no such repository' }));
    renderAt('/playbooks?tab=plugins&add=1&source=acme%2Fnope');
    expect(await screen.findByRole('alert')).toHaveTextContent('No such repository');
    expect(screen.getByLabelText('GitHub repository')).toHaveValue('acme/nope');
  });

  it('previews an uploaded zip', async () => {
    renderAt('/playbooks?tab=plugins&add=1');
    const file = new File(['zip'], 'lab.zip', { type: 'application/zip' });
    fireEvent.change(screen.getByLabelText('Plugin zip'), { target: { files: [file] } });
    await screen.findByRole('checkbox', { name: 'graphql-notes' });
    expect(h.api.plugins.preview).toHaveBeenCalledWith({ file });
  });

  it('reviews an update before applying it', async () => {
    renderAt('/playbooks?tab=plugins');
    fireEvent.click(await screen.findByRole('button', { name: 'Update lab-skills' }));
    expect(await screen.findByText('gone-notes')).toBeInTheDocument();
    expect(url().get('update')).toBe('plg-1');
    expect(screen.getByText('You edited this skill, so your version stays')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'saml-notes' })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('checkbox', { name: 'old-choice' })).toHaveAttribute('aria-checked', 'false');
    fireEvent.click(screen.getByRole('button', { name: 'Read jwt-notes' }));
    expect(screen.getByText('Fresh words')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Current text' }));
    expect(screen.getByText('Stale words')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(h.api.plugins.update).toHaveBeenCalledTimes(1);
    fireEvent.click(await screen.findByRole('button', { name: 'Apply' }));
    await waitFor(() =>
      expect(h.api.plugins.update).toHaveBeenLastCalledWith('plg-1', { apply: true, commit: 'b'.repeat(40), skills: ['saml-notes'] }),
    );
  });

  it('opens the zip picker from a button the keyboard can reach', () => {
    renderAt('/playbooks?tab=plugins&add=1');
    const picker = vi.spyOn(screen.getByLabelText<HTMLInputElement>('Plugin zip'), 'click');
    const button = screen.getByRole('button', { name: 'Upload a zip' });
    button.focus();
    expect(button).toHaveFocus();
    fireEvent.click(button);
    expect(picker).toHaveBeenCalledTimes(1);
  });

  it('names the playbooks an update skipped', async () => {
    renderAt('/playbooks?tab=plugins&update=plg-1');
    const apply = await screen.findByRole('button', { name: 'Apply' });
    const current = await h.api.plugins.update();
    h.api.plugins.update.mockResolvedValueOnce({
      ...current, applied: true, skipped: [{ name: 'saml-notes', reason: 'a custom playbook already has this name' }],
    });
    fireEvent.click(apply);
    await waitFor(() =>
      expect(h.toast).toHaveBeenCalledWith(
        'Plugin updated. Skipped saml-notes: a custom playbook already has this name.',
        'warning',
      ),
    );
  });

  it('names the playbooks an update kept because they were edited meanwhile', async () => {
    renderAt('/playbooks?tab=plugins&update=plg-1');
    const apply = await screen.findByRole('button', { name: 'Apply' });
    const current = await h.api.plugins.update();
    h.api.plugins.update.mockResolvedValueOnce({
      ...current, applied: true,
      kept: [...current.kept, { name: 'jwt-notes', reason: 'you edited this skill, so your version stays' }],
    });
    fireEvent.click(apply);
    await waitFor(() =>
      expect(h.toast).toHaveBeenCalledWith(
        'Plugin updated. Kept jwt-notes: you edited this skill, so your version stays.',
        'warning',
      ),
    );
  });

  it('forgets the choices made for another repository when going back in the browser', async () => {
    const first = await h.api.plugins.preview();
    const path = first.skills.find((s) => s.name === 'broken')!.path;
    const second = { ...first, skills: [{ ...first.skills[0]!, name: 'other-notes', path }] };
    h.api.plugins.preview.mockResolvedValueOnce(first).mockResolvedValueOnce(second);
    renderAt('/playbooks?tab=plugins&add=1&source=acme%2Ffirst');
    fireEvent.click(await screen.findByRole('button', { name: 'Back' }));
    fireEvent.change(await screen.findByLabelText('GitHub repository'), { target: { value: 'acme/second' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    fireEvent.click(await screen.findByRole('checkbox', { name: 'other-notes' }));
    fireEvent.click(screen.getByRole('button', { name: 'Browser back', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'Browser back', hidden: true }));
    expect(await screen.findByRole('checkbox', { name: 'broken' })).toHaveAttribute('aria-checked', 'false');
    expect(screen.getByRole('button', { name: 'Install 2 playbooks' })).toBeInTheDocument();
  });

  it('previews a second zip that has the same name, size and date', async () => {
    renderAt('/playbooks?tab=plugins&add=1');
    h.api.plugins.preview.mockReturnValueOnce(new Promise(() => {}));
    const zip = (text: string) => new File([text], 'lab.zip', { type: 'application/zip', lastModified: 1 });
    const [one, two] = [zip('one'), zip('two')];
    fireEvent.change(screen.getByLabelText('Plugin zip'), { target: { files: [one] } });
    await waitFor(() => expect(h.api.plugins.preview).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText('Plugin zip'), { target: { files: [two] } });
    await screen.findByRole('checkbox', { name: 'graphql-notes' });
    expect(h.api.plugins.preview).toHaveBeenCalledTimes(2);
    expect((h.api.plugins.preview.mock.lastCall as unknown as [{ file: File }])[0].file).toBe(two);
  });

  it('says which format was recognised', async () => {
    renderAt('/playbooks?tab=plugins&add=1&source=acme%2Flab-skills');
    expect(await screen.findByText('Format: REDCELL plugin')).toBeInTheDocument();
    expect(screen.queryByText('Choose a plugin')).toBeNull();
    expect(screen.queryByText(/files? not imported:/)).toBeNull();
  });

  describe('a repository that lists several plugins', () => {
    beforeEach(() => {
      h.api.plugins.preview.mockImplementation(async (input?: PluginInput) => (input?.plugin ? h.picked : h.market));
    });
    afterEach(() => {
      h.api.plugins.preview.mockImplementation(async () => h.preview);
    });

    it('asks for one, keeps the choice in the address and installs only that one', async () => {
      renderAt('/playbooks?tab=plugins&add=1&source=acme%2Fmarket');
      fireEvent.click(await screen.findByRole('button', { name: 'Choose a plugin' }));
      expect(screen.queryByRole('button', { name: /^Install/ })).toBeNull();
      expect(document.querySelector('select')).toBeNull();
      fireEvent.click(screen.getByRole('button', { name: /^web-kit/ }));
      expect(await screen.findByText('Format: Codex plugin')).toBeInTheDocument();
      expect(url().get('pick')).toBe('web-kit');
      expect(screen.getByText('6 files not imported: 3 hook files, 2 MCP server files, 1 script')).toBeInTheDocument();
      expect(screen.getByText('Slash command, 2 KB')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Install 2 playbooks' }));
      await waitFor(() =>
        expect(h.api.plugins.install).toHaveBeenCalledWith(
          { source: 'acme/market', plugin: 'web-kit' }, 'a'.repeat(40), ['graphql-notes', 'triage'],
        ),
      );
      await waitFor(() => expect(url().toString()).toBe('tab=plugins'));
    });

    it('closes only the open list with Escape, then the dialog', async () => {
      renderAt('/playbooks?tab=plugins&add=1&source=acme%2Fmarket');
      fireEvent.click(await screen.findByRole('button', { name: 'Choose a plugin' }));
      fireEvent.keyDown(screen.getByPlaceholderText('Search plugins'), { key: 'Escape' });
      expect(screen.queryByPlaceholderText('Search plugins')).toBeNull();
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      fireEvent.keyDown(document.body, { key: 'Escape' });
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    });

    it('opens the chosen plugin again after a refresh and goes back to the list', async () => {
      renderAt('/playbooks?tab=plugins&add=1&source=acme%2Fmarket&pick=web-kit');
      expect(await screen.findByRole('button', { name: 'Install 2 playbooks' })).toBeInTheDocument();
      expect(h.api.plugins.preview).toHaveBeenCalledWith({ source: 'acme/market', plugin: 'web-kit' });
      fireEvent.click(screen.getByRole('button', { name: 'Back' }));
      expect(await screen.findByRole('button', { name: 'Choose a plugin' })).toBeInTheDocument();
      expect(url().get('pick')).toBeNull();
      expect(url().get('source')).toBe('acme/market');
    });

    it('previews a plugin kept elsewhere only when asked', async () => {
      renderAt('/playbooks?tab=plugins&add=1&source=acme%2Fmarket');
      const link = await screen.findByRole('button', { name: 'Preview other/far@v2, folder kits/far' });
      expect(screen.getByText('Not kept in a GitHub repository, so it cannot be previewed here')).toBeInTheDocument();
      expect(h.api.plugins.preview).toHaveBeenCalledTimes(1);
      fireEvent.click(link);
      await waitFor(() =>
        expect(h.api.plugins.preview).toHaveBeenLastCalledWith({ source: 'other/far@v2', plugin: './kits/far' }),
      );
      expect([url().get('source'), url().get('pick')]).toEqual(['other/far@v2', './kits/far']);
    });
  });

  it('asks before removing a plugin', async () => {
    renderAt('/playbooks?tab=plugins');
    fireEvent.click(await screen.findByRole('button', { name: 'Remove lab-skills' }));
    expect(h.api.plugins.remove).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(h.api.plugins.remove).toHaveBeenCalledWith('plg-1'));
  });

  it('names the plugin in the playbook list and locks the switch while the plugin is off', async () => {
    h.state.skills = [{
      name: 'jwt-notes', description: 'About jwt.', kinds: [], keywords: [], source: 'plugin', enabled: false,
      overridesBuiltin: false, customized: true, pluginId: 'plg-1', pluginName: 'lab-skills', pluginEnabled: false,
    }];
    renderAt('/playbooks');
    const row = (await screen.findByText('jwt-notes', { selector: '.nn' })).closest('tr') as HTMLElement;
    expect(within(row).getByText('Plugin: lab-skills')).toBeInTheDocument();
    expect(within(row).getByRole('switch')).toBeDisabled();
  });

  it('drops fixed inner scroll areas on phones across plugin dialogs', async () => {
    const first = renderAt('/playbooks?tab=plugins&add=1&source=acme%2Flab-skills');
    const previewCheckbox = await screen.findByRole('checkbox', { name: 'graphql-notes' });
    const previewList = previewCheckbox.closest('.overflow-y-auto') as HTMLElement;
    expect(previewList).toHaveClass('max-h-[45vh]', 'overflow-y-auto', 'phone:max-h-none', 'phone:overflow-visible');
    expect(previewList.style.maxHeight).toBe('');

    fireEvent.click(screen.getByRole('button', { name: 'Read graphql-notes' }));
    const skillPre = (await screen.findByText(/<!-- raw graphql-notes -->/)).closest('pre') as HTMLElement;
    expect(skillPre).toHaveClass('max-h-[55vh]', 'overflow-auto', 'phone:max-h-none', 'phone:overflow-visible');
    expect(skillPre.style.maxHeight).toBe('');
    first.unmount();

    h.api.plugins.preview.mockResolvedValueOnce(h.market);
    const second = renderAt('/playbooks?tab=plugins&add=1&source=acme%2Fmarket');
    const otherButton = await screen.findByRole('button', { name: 'Preview other/far@v2, folder kits/far' });
    const otherList = otherButton.closest('.overflow-y-auto') as HTMLElement;
    expect(otherList).toHaveClass('max-h-[40vh]', 'overflow-y-auto', 'phone:max-h-none', 'phone:overflow-visible');
    expect(otherList.style.maxHeight).toBe('');
    second.unmount();

    renderAt('/playbooks?tab=plugins&update=plg-1');
    const removedItem = await screen.findByText('gone-notes');
    const updateList = removedItem.closest('.overflow-y-auto') as HTMLElement;
    expect(updateList).toHaveClass('max-h-[60vh]', 'overflow-y-auto', 'phone:max-h-none', 'phone:overflow-visible');
    expect(updateList.style.maxHeight).toBe('');
  });
});
