import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { Skill, SkillDetail } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const base = { keywords: ['probe'], enabled: true, overridesBuiltin: false, customized: false };
  const skills: Skill[] = [
    { ...base, name: 'Cross-site scripting testing', description: 'Find XSS.', kinds: ['network'], source: 'builtin' },
    { ...base, name: 'Kerberoasting', description: 'Roast service tickets.', kinds: ['network'], source: 'custom', customized: true },
    { ...base, name: 'Passive OSINT', description: 'Collect public footprint.', kinds: ['osint'], source: 'builtin', enabled: false, customized: true },
    { ...base, name: 'SQL injection testing', description: 'Test for SQLi.', kinds: ['network', 'general'], source: 'custom', overridesBuiltin: true, customized: true },
    { ...base, name: 'Team recon notes', description: 'House recon rules.', kinds: [], source: 'directory' },
  ];
  const detail = (s: Skill): SkillDetail => ({
    ...s,
    tools: [],
    publicTargetsOnly: false,
    body: `---\nname: ${s.name}\ndescription: ${s.description}\n---\n\n## Steps\n\nGuidance for ${s.name}.`,
  });
  const api = {
    skills: {
      list: vi.fn(async () => skills),
      get: vi.fn(async (name: string) => detail(skills.find((s) => s.name === name)!)),
      save: vi.fn(),
      setEnabled: vi.fn(async (name: string, enabled: boolean) => ({ ...detail(skills.find((s) => s.name === name)!), enabled })),
      remove: vi.fn(async () => undefined),
    },
    plugins: {
      list: vi.fn(async () => []),
      marketplaces: vi.fn(async () => []),
    },
  };
  return { skills, api, toast: vi.fn() };
});

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { PlaybooksPage } from './PlaybooksPage';

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/playbooks']}>
        <PlaybooksPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rowFor = (name: string) => screen.getByText(name, { selector: '.nn' }).closest('tr') as HTMLElement;

describe('PlaybooksPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('lists playbooks with where they come from', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    expect(within(rowFor('Cross-site scripting testing')).getByText('Built in')).toBeInTheDocument();
    expect(within(rowFor('Kerberoasting')).getByText('Custom')).toBeInTheDocument();
    expect(within(rowFor('Team recon notes')).getByText('From the skills folder')).toBeInTheDocument();
    expect(within(rowFor('Team recon notes')).getByText('All kinds')).toBeInTheDocument();
    const edited = rowFor('SQL injection testing');
    expect(within(edited).getByText('Built in')).toBeInTheDocument();
    expect(within(edited).getByText('Edited')).toBeInTheDocument();
    expect(rowFor('Passive OSINT')).toHaveClass('off');
    expect(screen.getByRole('switch', { name: 'Passive OSINT' })).toHaveAttribute('aria-checked', 'false');
    expect(screen.getByRole('switch', { name: 'Kerberoasting' })).toHaveAttribute('aria-checked', 'true');
  });

  it('filters by text and by kind', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    fireEvent.change(screen.getByLabelText('Filter playbooks'), { target: { value: 'roast' } });
    expect(screen.getAllByRole('switch')).toHaveLength(1);
    expect(screen.getByText('Kerberoasting', { selector: '.nn' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Filter playbooks'), { target: { value: 'nothing like this' } });
    expect(screen.getByText('No playbooks match.')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Filter playbooks'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: /Kind: All/ }));
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'OSINT' }));
    const names = screen.getAllByRole('switch').map((s) => s.getAttribute('aria-label'));
    expect(names).toEqual(['Passive OSINT', 'Team recon notes']);
  });

  it('turns a playbook off from its switch', async () => {
    renderPage();
    const sw = await screen.findByRole('switch', { name: 'Kerberoasting' });
    fireEvent.click(sw);
    await waitFor(() => expect(h.api.skills.setEnabled).toHaveBeenCalledWith('Kerberoasting', false));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Playbook turned off', 'success'));
  });

  it.each([
    ['the reason the server gives', { status: 409, detail: 'Turn on the web-kit plugin to use this playbook.' }, 'Turn on the web-kit plugin to use this playbook.'],
    ['a general message without a reason', { status: 500 }, 'Could not change the playbook'],
  ])('shows %s when a playbook cannot be turned on', async (_, error, message) => {
    h.api.skills.setEnabled.mockRejectedValueOnce(Object.assign(new Error('refused'), error));
    renderPage();
    fireEvent.click(await screen.findByRole('switch', { name: 'Passive OSINT' }));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith(message, 'error'));
  });

  const openEditor = async (row: string) => {
    renderPage();
    await screen.findByText(row, { selector: '.nn' });
    fireEvent.click(rowFor(row));
    fireEvent.click(await screen.findByRole('button', { name: /^Edit/ }));
    return (await screen.findByLabelText('Markdown')) as HTMLTextAreaElement;
  };
  const question = () => screen.queryByRole('dialog', { name: 'Discard changes' });

  it.each([
    ['Escape', () => fireEvent.keyDown(document, { key: 'Escape' })],
    ['a click outside', () => fireEvent.mouseDown(document.querySelector('.rc-modal')!)],
    ['Cancel', () => fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))],
    ['the close button', () => fireEvent.click(screen.getByRole('button', { name: 'Close' }))],
  ])('asks before %s throws away edited text', async (_, close) => {
    const md = await openEditor('Kerberoasting');
    fireEvent.change(md, { target: { value: 'my new text' } });
    close();
    expect(question()).toBeInTheDocument();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(question()).not.toBeInTheDocument();
    expect(screen.getByLabelText('Markdown')).toHaveValue('my new text');

    close();
    fireEvent.click(within(question()!).getByRole('button', { name: 'Discard changes' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(h.api.skills.save).not.toHaveBeenCalled();
  });

  it('closes the editor without a question when nothing changed', async () => {
    const md = await openEditor('Kerberoasting');
    const before = md.value;
    fireEvent.change(md, { target: { value: 'my new text' } });
    fireEvent.change(md, { target: { value: before } });
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('asks before closing a new playbook that has a name', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    fireEvent.click(screen.getAllByRole('button', { name: /New playbook/ })[0]!);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Pivoting' } });
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(question()).toBeInTheDocument();
  });

  it('shows the server validation message in the editor', async () => {
    h.api.skills.save.mockRejectedValueOnce(
      Object.assign(new Error('422 Unprocessable Entity on /skills/Pivoting'), {
        status: 422,
        detail: 'kinds must be real session kinds',
      }),
    );
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    fireEvent.click(screen.getAllByRole('button', { name: /New playbook/ })[0]!);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Pivoting' } });
    const md = screen.getByLabelText('Markdown') as HTMLTextAreaElement;
    expect(md.value).toContain('name: Pivoting');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Kinds must be real session kinds');
    expect(h.api.skills.save).toHaveBeenCalledWith('Pivoting', md.value);
    expect(screen.getByRole('button', { name: 'Save' })).toBeInTheDocument();
  });

  it('blocks a save when the frontmatter name does not match', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    fireEvent.click(screen.getAllByRole('button', { name: /New playbook/ })[0]!);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Pivoting' } });
    const md = screen.getByLabelText('Markdown') as HTMLTextAreaElement;
    fireEvent.change(md, { target: { value: md.value.replace('name: Pivoting', 'name: Other') } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByRole('alert')).toHaveTextContent('must match the playbook name');
    expect(h.api.skills.save).not.toHaveBeenCalled();
  });

  it('offers delete for custom playbooks and reset only for changed built ins', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });

    fireEvent.click(rowFor('Cross-site scripting testing'));
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Reset/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Turn off' })).toBeInTheDocument();

    fireEvent.click(rowFor('SQL injection testing'));
    expect(screen.getByRole('button', { name: 'Reset to built in' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();

    fireEvent.click(rowFor('Passive OSINT'));
    expect(screen.getByRole('button', { name: 'Reset to built in' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Turn on' })).toBeInTheDocument();

    fireEvent.click(rowFor('Kerberoasting'));
    expect(screen.queryByRole('button', { name: /^Reset/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = screen.getByText(/Delete "Kerberoasting"\?/).closest('.rc-modal-panel') as HTMLElement;
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(h.api.skills.remove).toHaveBeenCalledWith('Kerberoasting'));
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Playbook deleted', 'success'));
  });

  it('renders the playbook body without its frontmatter', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    fireEvent.click(rowFor('Kerberoasting'));
    const text = await screen.findByText(/Guidance for Kerberoasting/);
    expect(text.textContent).not.toContain('description:');
  });

  it('marks the active Playbooks or Plugins tab with aria-pressed', async () => {
    renderPage();
    await screen.findByText('Kerberoasting', { selector: '.nn' });
    const playbooks = screen.getByRole('button', { name: 'Playbooks' });
    const plugins = screen.getByRole('button', { name: 'Plugins' });
    expect(playbooks).toHaveAttribute('aria-pressed', 'true');
    expect(plugins).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(plugins);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Plugins' })).toHaveAttribute('aria-pressed', 'true'));
    expect(screen.getByRole('button', { name: 'Playbooks' })).toHaveAttribute('aria-pressed', 'false');
  });
});
