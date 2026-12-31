import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({
  ui: { activeSessionId: 'ses-1' },
  api: {
    interceptions: {
      listRules: vi.fn(async () => []),
      listEvents: vi.fn(async (): Promise<unknown[]> => []),
      createRule: vi.fn(),
      decideEvent: vi.fn(),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { InterceptionPanel } from './InterceptionPanel';

const patternInput = () => screen.getByPlaceholderText('e.g. nmap, rm -rf, .sql');
const toolInput = () => screen.getByPlaceholderText('any');
const addButton = () => screen.getByRole('button', { name: '+ Add rule' });

async function submitRule() {
  const user = userEvent.setup();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <InterceptionPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole('button', { name: 'Rules' }));
  await user.type(patternInput(), 'rm -rf');
  await user.type(toolInput(), 'shell');
  await user.click(addButton());
  return user;
}

beforeEach(() => {
  act(() => useToasts.setState({ toasts: [] }));
  h.api.interceptions.createRule.mockReset();
  h.api.interceptions.decideEvent.mockReset();
  h.api.interceptions.listEvents.mockReset().mockResolvedValue([]);
});

describe('InterceptionPanel add rule form', () => {
  it('keeps the text and shows the reason when the server refuses the rule', async () => {
    h.api.interceptions.createRule.mockRejectedValue(Object.assign(new Error('404'), { detail: 'session not found' }));
    await submitRule();

    await waitFor(() => expect(useToasts.getState().toasts).toHaveLength(1));
    expect(useToasts.getState().toasts[0]).toMatchObject({ title: 'session not found', tone: 'error' });
    expect(patternInput()).toHaveValue('rm -rf');
    expect(toolInput()).toHaveValue('shell');
    expect(addButton()).toBeEnabled();
  });

  it('shows the reason when the rule is refused after leaving the tab', async () => {
    let refuse: (err: unknown) => void = () => undefined;
    h.api.interceptions.createRule.mockReturnValue(new Promise((_resolve, reject) => { refuse = reject; }));
    const user = await submitRule();
    await user.click(screen.getByRole('button', { name: 'Pending' }));

    await act(async () => refuse(new Error('500')));
    await waitFor(() => expect(useToasts.getState().toasts).toHaveLength(1));
    expect(useToasts.getState().toasts[0]).toMatchObject({ title: 'The rule could not be saved.', tone: 'error' });
  });

  it('clears the text only after the rule is saved', async () => {
    let save: (rule: unknown) => void = () => undefined;
    h.api.interceptions.createRule.mockReturnValue(new Promise((resolve) => { save = resolve; }));
    const user = await submitRule();

    expect(patternInput()).toHaveValue('rm -rf');
    await waitFor(() => expect(addButton()).toBeDisabled());
    await user.click(addButton());
    expect(h.api.interceptions.createRule).toHaveBeenCalledTimes(1);

    await act(async () => save({ id: 'rule-1' }));
    await waitFor(() => expect(patternInput()).toHaveValue(''));
    expect(toolInput()).toHaveValue('');
  });

  it('keeps text typed while the rule is being saved', async () => {
    let save: (rule: unknown) => void = () => undefined;
    h.api.interceptions.createRule.mockReturnValue(new Promise((resolve) => { save = resolve; }));
    const user = await submitRule();
    await user.clear(patternInput());
    await user.type(patternInput(), 'nmap');

    await act(async () => save({ id: 'rule-1' }));
    await waitFor(() => expect(toolInput()).toHaveValue(''));
    expect(patternInput()).toHaveValue('nmap');
  });
});

const COMMAND = `curl -s https://target.example/${'a'.repeat(200)} | tee out.txt\nrm -rf /tmp/work`;
const pending = (id: string, args: Record<string, unknown>) => ({
  id, runId: 'run-1', sessionId: 'ses-1', toolName: 'shell', arguments: args,
  status: 'pending', createdAt: new Date().toISOString(),
});

function renderPending() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <InterceptionPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

describe('InterceptionPanel pending calls', () => {
  it('shows every argument in full, with line breaks kept', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([
      pending('ev-1', { command: COMMAND, timeout: 30, env: { MODE: 'fast' } }),
    ]);
    renderPending();

    const command = await screen.findByText((_text, el) => el?.tagName === 'DD' && el.textContent === COMMAND);
    expect(command).toHaveClass('whitespace-pre-wrap');
    expect(command.closest('.truncate')).toBeNull();
    expect(screen.getByText('timeout').nextSibling).toHaveTextContent('30');
    expect(screen.getByText('env').nextSibling?.textContent).toBe('{\n  "MODE": "fast"\n}');
  });

  it('tells text apart from the number or value it looks like', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([
      pending('ev-1', { text: 'false', flag: false, port: '80', blank: '', body: '{"a": 1}', pretty: '{\n  "a": 1\n}', plain: 'whoami' }),
    ]);
    renderPending();

    const shown = async (name: string) => (await screen.findByText(name)).nextSibling?.textContent;
    expect(await shown('text')).toBe('"false"');
    expect(await shown('flag')).toBe('false');
    expect(await shown('port')).toBe('"80"');
    expect(await shown('blank')).toBe('""');
    expect(await shown('body')).toBe('{"a": 1}');
    expect(await shown('pretty')).toBe('"{\n  "a": 1\n}"');
    expect(await shown('plain')).toBe('whoami');
  });

  it('keeps quotes that are part of the text apart from the quotes it adds', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([
      pending('ev-1', { once: '"echo hello"', twice: '""echo hello""', open: '"echo' }),
    ]);
    renderPending();

    const shown = async (name: string) => (await screen.findByText(name)).nextSibling?.textContent;
    expect(await shown('once')).toBe('""echo hello""');
    expect(await shown('twice')).toBe('"""echo hello"""');
    expect(await shown('open')).toBe('""echo"');
  });

  it('says so when a call has no arguments', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([pending('ev-1', {})]);
    renderPending();
    expect(await screen.findByText('none')).toBeInTheDocument();
  });

  it('locks only the decided call, and removes it even if the list cannot be reloaded', async () => {
    const first = pending('ev-1', { command: 'id' });
    const second = pending('ev-2', { command: 'whoami' });
    h.api.interceptions.listEvents.mockResolvedValue([first, second]);
    let decided: (event: unknown) => void = () => undefined;
    h.api.interceptions.decideEvent.mockReturnValue(new Promise((resolve) => { decided = resolve; }));
    const user = renderPending();

    const [approve, approveOther] = await screen.findAllByRole('button', { name: 'Approve' }) as [HTMLElement, HTMLElement];
    const [deny] = screen.getAllByRole('button', { name: 'Deny' }) as [HTMLElement];
    await user.click(approve);
    await waitFor(() => expect(approve).toBeDisabled());
    expect(approve).toHaveAttribute('aria-busy', 'true');
    expect(deny).toBeDisabled();
    expect(approveOther).toBeEnabled();
    await user.click(deny);
    expect(h.api.interceptions.decideEvent).toHaveBeenCalledTimes(1);
    expect(h.api.interceptions.decideEvent).toHaveBeenCalledWith(
      'ses-1', 'ev-1', { status: 'approved', decidedBy: 'human' },
    );

    h.api.interceptions.listEvents.mockRejectedValue(new Error('500'));
    await act(async () => decided({ ...first, status: 'approved' }));
    await waitFor(() => expect(screen.queryByText('id')).toBeNull());
    expect(screen.getByText('whoami')).toBeInTheDocument();
  });

  it('keeps a call locked when the tab is left and opened again', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([pending('ev-1', { command: 'id' })]);
    let decided: (event: unknown) => void = () => undefined;
    h.api.interceptions.decideEvent.mockReturnValue(new Promise((resolve) => { decided = resolve; }));
    const user = renderPending();

    await user.click(await screen.findByRole('button', { name: 'Approve' }));
    await user.click(screen.getByRole('button', { name: 'Rules' }));
    await user.click(screen.getByRole('button', { name: 'Pending' }));
    expect(screen.getByRole('button', { name: 'Deny' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Rules' }));
    h.api.interceptions.listEvents.mockResolvedValue([]);
    await act(async () => decided({ id: 'ev-1' }));
    await user.click(screen.getByRole('button', { name: 'Pending' }));
    expect(screen.queryByRole('button', { name: 'Deny' })).toBeNull();
  });

  it('shows the reason and allows another try when a decision fails', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([pending('ev-1', { command: 'id' })]);
    h.api.interceptions.decideEvent.mockRejectedValue(new Error('500'));
    const user = renderPending();

    await user.click(await screen.findByRole('button', { name: 'Deny' }));
    await waitFor(() => expect(useToasts.getState().toasts).toHaveLength(1));
    expect(useToasts.getState().toasts[0]).toMatchObject({ title: 'The decision could not be sent.', tone: 'error' });
    expect(screen.getByRole('button', { name: 'Deny' })).toBeEnabled();
  });

  it('names each field for screen readers while the table headers are hidden', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([pending('ev-1', { command: 'id' })]);
    renderPending();
    await screen.findByRole('table');
    for (const name of ['Tool', 'Arguments', 'Rule', 'When']) {
      const cell = document.querySelector(`td[data-label="${name}"]`);
      const label = cell?.querySelector('.sr-only');
      expect(label?.textContent).toBe(`${name}: `);
      expect(label).toHaveClass('phone:hidden');
    }
  });

  it('approves all pending calls of the same kind for this run and uses the stacked card layout', async () => {
    const first = pending('ev-1', { command: 'id' });
    const sameTool = pending('ev-2', { command: 'whoami' });
    const otherTool = { ...pending('ev-3', { port: 4444 }), toolName: 'start_listener' };
    h.api.interceptions.listEvents.mockResolvedValue([first, sameTool, otherTool]);
    h.api.interceptions.decideEvent.mockResolvedValue({ ...first, status: 'approved' });
    const user = renderPending();

    const table = await screen.findByRole('table');
    expect(table).toHaveClass('interception-pending-cards');
    const [approveAll] = screen.getAllByRole('button', { name: 'Approve all of this kind for this run' }) as [HTMLElement];
    h.api.interceptions.listEvents.mockRejectedValue(new Error('500'));
    await user.click(approveAll);

    expect(h.api.interceptions.decideEvent).toHaveBeenCalledWith(
      'ses-1',
      'ev-1',
      { status: 'approved', decidedBy: 'human', approveToolForRun: true },
    );
    await waitFor(() => expect(screen.queryByText('id')).toBeNull());
    expect(screen.queryByText('whoami')).toBeNull();
    expect(screen.getByText('start_listener')).toBeInTheDocument();
  });
});

describe('InterceptionPanel relative times', () => {
  it('keeps counting while the events do not change', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      h.api.interceptions.listEvents.mockResolvedValue([
        {
          id: 'ev-1', sessionId: 'ses-1', runId: 'run-1', toolName: 'run_command', status: 'pending',
          arguments: { command: 'id' }, createdAt: new Date(Date.now() - 5000).toISOString(),
        },
      ]);
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <InterceptionPanel />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      expect(await screen.findByText(/^\d+s ago$/)).toBeInTheDocument();
      await act(() => vi.advanceTimersByTimeAsync(5 * 60_000));
      expect(screen.getByText('5m ago')).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

const decided = (
  id: string,
  status: 'approved' | 'denied',
  args: Record<string, unknown>,
  toolName = 'run_command',
) => ({
  id,
  runId: 'run-1',
  sessionId: 'ses-1',
  toolName,
  arguments: args,
  status,
  decidedBy: 'human',
  decidedAt: new Date().toISOString(),
  createdAt: new Date().toISOString(),
});

async function renderHistory() {
  const user = userEvent.setup();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <InterceptionPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole('button', { name: 'History' }));
  return user;
}

describe('InterceptionPanel history tab', () => {
  it('shows the arguments for approved and denied calls', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([
      decided('ev-1', 'approved', { command: 'whoami' }),
      decided('ev-2', 'denied', { command: 'rm -rf /tmp/work' }),
      decided('ev-3', 'approved', {}),
    ]);
    await renderHistory();

    const rows = (await screen.findAllByRole('row')).slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).getByText('whoami')).toBeInTheDocument();
    expect(within(rows[0]!).getByText('approved')).toBeInTheDocument();
    expect(within(rows[0]!).queryByRole('button', { name: 'Show all' })).toBeNull();

    expect(within(rows[1]!).getByText('rm -rf /tmp/work')).toBeInTheDocument();
    expect(within(rows[1]!).getByText('denied')).toBeInTheDocument();

    expect(within(rows[2]!).getByText('none')).toBeInTheDocument();
    expect(within(rows[2]!).queryByRole('button', { name: 'Show all' })).toBeNull();

    const headers = screen.getAllByRole('columnheader').map((el) => el.textContent);
    expect(headers).toEqual(['Tool', 'Arguments', 'Status', 'Decided by', 'When']);
  });

  it('clamps long arguments and toggles them with Show all', async () => {
    h.api.interceptions.listEvents.mockResolvedValue([
      decided('ev-long', 'approved', { command: COMMAND }),
      decided('ev-multi', 'denied', { command: 'echo 1\necho 2\necho 3' }),
    ]);
    const user = await renderHistory();

    const buttons = await screen.findAllByRole('button', { name: 'Show all' });
    expect(buttons).toHaveLength(2);
    const firstBtn = buttons[0]!;
    expect(firstBtn).toHaveAttribute('aria-expanded', 'false');
    expect(firstBtn).toHaveClass('phone:min-h-[var(--rc-tap-min)]');

    const command = screen.getByText((_text, el) => el?.tagName === 'DD' && el.textContent === COMMAND);
    const clamped = command.closest('dl')?.parentElement as HTMLElement;
    expect(clamped).toHaveClass('line-clamp-3');

    await user.click(firstBtn);
    expect(firstBtn).toHaveAttribute('aria-expanded', 'true');
    expect(firstBtn).toHaveTextContent('Show less');
    expect(clamped).not.toHaveClass('line-clamp-3');

    await user.click(firstBtn);
    expect(firstBtn).toHaveAttribute('aria-expanded', 'false');
    expect(firstBtn).toHaveTextContent('Show all');
    expect(clamped).toHaveClass('line-clamp-3');
  });
});
