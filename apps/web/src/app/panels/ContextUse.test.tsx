import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom';
import { createMockClient, type Agent, type ApiClient, type ChatMessage, type Run } from '@redcell/api-client';
import { readDraft, useChatDrafts } from '@/store/chatDrafts';
import { useUI } from '@/store/ui';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, mobile: false }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/lib/useIsMobile', () => ({ useIsMobile: () => h.mobile }));

import { AgentsPanel } from './AgentsPanel';
import { ChatPanel, threadRows, withCompactions } from './ChatPanel';
import { ContextPanel } from './ContextPanel';
import { SpendLine } from './agents/SpendLine';
import { useWatchedAgentParam } from './agents/useSelectAgent';

configure({ asyncUtilTimeout: 8000 });
vi.setConfig({ testTimeout: 20_000 });

const RUN = 'run-acme-1';
let search = '';

function Console({ children }: { children: React.ReactNode }) {
  search = useLocation().search;
  useWatchedAgentParam(true);
  return <>{children}</>;
}

function show(children: React.ReactNode, url = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={[url]}>
      <QueryClientProvider client={qc}>
        <Console>{children}</Console>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

const param = (key: string) => new URLSearchParams(search).get(key);
const meter = () => screen.findByRole('button', { name: /^Context: / });

beforeEach(() => {
  h.client = createMockClient();
  h.mobile = false;
  search = '';
  Element.prototype.scrollTo = () => undefined;
  useToasts.setState({ toasts: [] });
  useChatDrafts.setState({ drafts: {} });
  useUI.setState({ activeRunId: RUN, activeSessionId: 'ses-acme', selection: null });
});

describe('the context meter', () => {
  it('shows how full the context is and opens the details', async () => {
    show(<ChatPanel />);
    const button = await meter();
    expect(button).toHaveAccessibleName('Context: 56% used');
    fireEvent.click(button);
    const box = screen.getByRole('dialog', { name: 'Context' });
    expect(within(box).getByText('147K of 262K tokens')).toBeInTheDocument();
    expect(within(box).getByText('Compacts by itself at 210K. Compacted 2 times.')).toBeInTheDocument();
    expect(await within(box).findByRole('button', { name: /web-exploit/ })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Context' })).not.toBeInTheDocument();
  });

  it('takes the focus when it is opened with a click, not by hovering', async () => {
    show(<ChatPanel />);
    const button = await meter();
    const before = document.activeElement;
    fireEvent.pointerEnter(button.parentElement as HTMLElement, { pointerType: 'mouse' });
    const box = await screen.findByRole('dialog', { name: 'Context' });
    expect(document.activeElement).toBe(before);
    fireEvent.click(button);
    expect(box).toContainElement(document.activeElement as HTMLElement);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(button).toHaveFocus();
  });

  it('goes on from the meter when Tab leaves it', async () => {
    const user = userEvent.setup();
    show(<ChatPanel />);
    const button = await meter();
    button.focus();
    await user.tab();
    const after = document.activeElement;

    button.focus();
    await user.keyboard('{Enter}');
    expect(screen.getByRole('dialog', { name: 'Context' })).toHaveFocus();
    await user.tab({ shift: true });
    expect(button).toHaveFocus();
    expect(screen.queryByRole('dialog', { name: 'Context' })).not.toBeInTheDocument();

    await user.keyboard('{Enter}');
    within(screen.getByRole('dialog', { name: 'Context' })).getByRole('button', { name: 'Compact now' }).focus();
    await user.tab();
    expect(after).toHaveFocus();
    expect(screen.queryByRole('dialog', { name: 'Context' })).not.toBeInTheDocument();
  });

  it('opens a sub-agent from the details', async () => {
    show(<ChatPanel />);
    fireEvent.click(await meter());
    fireEvent.click(await screen.findByRole('button', { name: /auth-tester/ }));
    expect(param('agent')).toBe('ag-auth');
    expect(screen.queryByRole('dialog', { name: 'Context' })).not.toBeInTheDocument();
  });

  it('asks for a compaction and waits for it', async () => {
    const compact = vi.spyOn(h.client.runs, 'compact');
    show(<ChatPanel />);
    fireEvent.click(await meter());
    fireEvent.click(screen.getByRole('button', { name: 'Compact now' }));
    expect(await screen.findByRole('button', { name: 'Compacting before the next step' })).toBeDisabled();
    expect(compact).toHaveBeenCalledWith(RUN, undefined);
  });

  it('shows tokens without a percentage when the size is not known', async () => {
    useUI.setState({ activeRunId: 'run-globex-1', activeSessionId: 'ses-globex' });
    show(<ChatPanel />);
    expect(await meter()).toHaveAccessibleName('Context: 48K tokens');
  });

  it('says when it compacts and that the cost is unknown for a model outside the catalog', async () => {
    const context = h.client.runs.context.bind(h.client.runs);
    vi.spyOn(h.client.runs, 'context').mockImplementation(async (id) => {
      const found = await context(id);
      return { ...found, agent: found.agent && { ...found.agent, model: 'vendor/text-model', costUsd: 0 } };
    });
    useUI.setState({ activeRunId: 'run-globex-1', activeSessionId: 'ses-globex' });
    show(<ChatPanel />);
    fireEvent.click(await meter());
    const box = screen.getByRole('dialog', { name: 'Context' });
    expect(within(box).getByText('48K tokens')).toBeInTheDocument();
    expect(within(box).getByText(/^Compacts by itself at 102K/)).toBeInTheDocument();
    expect(await within(box).findByText('Unknown')).toBeInTheDocument();
    expect(box).not.toHaveTextContent('$0.00');
  });
});

describe('compactions in the chat', () => {
  it('shows a line that opens to the summary and the facts', async () => {
    show(<ChatPanel />);
    fireEvent.click(await screen.findByRole('button', { name: 'Context compacted: 182K to 24K tokens' }));
    expect(await screen.findByText('Asked to keep: keep the notes about the admin panel')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Facts kept from the run records' }));
    expect(screen.getByText(/Open shells/)).toBeInTheDocument();
  });

  it('sends the text after /compact as what to keep, not as a message', async () => {
    const compact = vi.spyOn(h.client.runs, 'compact');
    const send = vi.spyOn(h.client.chat, 'send');
    show(<ChatPanel />);
    await meter();
    const box = screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box, { target: { value: '/compact keep the admin notes' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(compact).toHaveBeenCalledWith(RUN, 'keep the admin notes'));
    expect(send).not.toHaveBeenCalled();
    expect(box).toHaveValue('');
  });
});

describe('agents with their use', () => {
  it('shows context, tokens and cost on each row and the totals of the run', async () => {
    show(<AgentsPanel />);
    const row = (await screen.findByText(/^Test JWT handling/)).closest('button')!;
    expect(row.querySelector('[data-context="ag-auth"]')).toHaveTextContent(/^\d+%$/);
    expect(row).toHaveTextContent(/\d+K tokens\$0\.\d\d/);
    const totals = screen.getByLabelText('Tokens and cost of this run');
    expect(within(totals).getByText('Orchestrator')).toBeInTheDocument();
    expect(within(totals).getByText('Sub-agents')).toBeInTheDocument();
  });

  it('sorts by cost in one list and keeps the order in the URL', async () => {
    show(<AgentsPanel />);
    fireEvent.click(await screen.findByRole('button', { name: /Sort by status/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Cost' }));
    expect(param('agentSort')).toBe('cost');
    expect(screen.queryByRole('region')).not.toBeInTheDocument();
    const names = screen.getAllByText(/^(content-mapper|recon|smtp-check)$/).map((n) => n.textContent);
    expect(names).toEqual(['content-mapper', 'recon', 'smtp-check']);
  });
});

describe('watching one agent', () => {
  it('opens from the URL with its objective, steps, output and findings', async () => {
    show(<ContextPanel />, '/?agent=ag-auth');
    const view = await screen.findByRole('region', { name: 'Activity of auth-tester' });
    expect(within(view).getByText(/^Test JWT handling on .oauth.token for/)).toBeInTheDocument();
    expect((await within(view).findAllByText('$ hashcat -m 16500 token.txt wordlist.txt --quiet')).length).toBeGreaterThan(0);
    expect(within(view).getAllByText('{"id":1,"email":"admin@acme-corp.io","role":"admin"}').length).toBeGreaterThan(0);
    expect(within(view).getByText('Running', { selector: 'li span' })).toBeInTheDocument();
    expect(within(view).getByText(/^Context: \d+K of 128K tokens/)).toBeInTheDocument();
  });

  it('is readable after the agent finished', async () => {
    show(<ContextPanel />, '/?agent=ag-recon');
    const view = await screen.findByRole('region', { name: 'Activity of recon' });
    expect(await within(view).findByText('18 subdomains, 11 of them resolve', { selector: 'li p' })).toBeInTheDocument();
    expect(within(view).queryByText('Follow live')).not.toBeInTheDocument();
  });

  it('stops following when scrolled up and follows again on request', async () => {
    show(<ContextPanel />, '/?agent=ag-auth');
    await screen.findAllByText(/hashcat/);
    const list = screen.getByTestId('agent-timeline');
    Object.defineProperty(list, 'scrollHeight', { value: 2000, configurable: true });
    Object.defineProperty(list, 'clientHeight', { value: 400, configurable: true });
    list.scrollTop = 100;
    fireEvent.scroll(list);
    fireEvent.click(screen.getByRole('button', { name: 'Follow live' }));
    expect(list.scrollTop).toBe(2000);
  });

  it('leaves the URL when a finding is selected', async () => {
    show(<ContextPanel />, '/?agent=ag-auth');
    fireEvent.click(await screen.findByRole('button', { name: /Auth bypass via JWT/ }));
    expect(useUI.getState().selection).toEqual({ type: 'finding', id: 'RC-002' });
    expect(param('agent')).toBeNull();
  });

  it('opens the view in its own tab on a phone', async () => {
    h.mobile = true;
    show(<AgentsPanel />);
    fireEvent.click(await screen.findByText(/^Test JWT handling/));
    expect([param('agent'), param('tab')]).toEqual(['ag-auth', 'context']);
  });
});

describe('the findings of an agent', () => {
  it('stay listed when their step is not among the loaded steps', async () => {
    const decisions = h.client.runs.decisions;
    h.client.runs.decisions = async (runId, params) => (await decisions(runId, params)).slice(0, 1);
    show(<ContextPanel />, '/?agent=ag-auth');
    const list = await screen.findByRole('list', { name: 'Findings of this agent' });
    expect(within(list).getByRole('button', { name: /Auth bypass via JWT/ })).toBeInTheDocument();
  });
});

describe('the result of an agent that ended', () => {
  it('is shown in full at the top', async () => {
    show(<ContextPanel />, '/?agent=ag-recon');
    const view = await screen.findByRole('region', { name: 'Activity of recon' });
    expect(within(view.querySelector('header')!).getByText('18 subdomains, 11 of them resolve')).toBeInTheDocument();
  });
});

describe('the total of a run', () => {
  const part = (tokens: number, costUsd = 0) =>
    ({ id: 'a', runId: 'r', name: 'orchestrator', role: 'root', status: 'done', action: '', calls: 1, inputTokens: tokens, costUsd }) as Agent;

  it.each([
    [2000, '2K'],
    [900, '1K'],
  ])('covers a run that reports %i tokens', (tokens, shown) => {
    render(<SpendLine root={part(1400)} executors={[]} run={{ tokens, costUsd: 0 } as Run} />);
    const totals = screen.getByLabelText('Tokens and cost of this run');
    expect(within(totals).getByText('Run').nextElementSibling).toHaveTextContent(shown);
  });
});

describe('the watched agent in the URL', () => {
  function Go({ to }: { to: string }) {
    const navigate = useNavigate();
    return <button onClick={() => navigate(to)}>go</button>;
  }
  const settle = (run: string) => act(() => useUI.setState({ activeRunId: run }));

  it('stays when the address of another run brings it along', async () => {
    show(<Go to="/?run=B&agent=agentB" />, '/?run=A&agent=agentA');
    settle('A');
    fireEvent.click(screen.getByRole('button', { name: 'go' }));
    settle('B');
    expect(param('agent')).toBe('agentB');
  });

  it('goes when it was left over from the previous run', () => {
    show(<Go to="/?run=B&agent=agentA" />, '/?run=A&agent=agentA');
    settle('A');
    fireEvent.click(screen.getByRole('button', { name: 'go' }));
    settle('B');
    expect(param('agent')).toBeNull();
  });
});

describe('the meter of a live run while an earlier run is open', () => {
  it('opens the agent together with its run', async () => {
    useUI.setState({ activeRunId: 'run-acme-0' });
    show(<ChatPanel />, '/?run=run-acme-0');
    fireEvent.click(await meter());
    fireEvent.click(await screen.findByRole('button', { name: /auth-tester/ }));
    expect([param('run'), param('agent')]).toEqual([RUN, 'ag-auth']);
  });
});

describe('a compaction that cannot be asked for', () => {
  async function refuse(then?: string) {
    let fail: (e: Error) => void = () => undefined;
    vi.spyOn(h.client.runs, 'compact').mockImplementation(() => new Promise((_, reject) => (fail = reject)));
    show(<ChatPanel />);
    await meter();
    const box = screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box, { target: { value: '/compact keep the admin notes' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(h.client.runs.compact).toHaveBeenCalled());
    if (then) fireEvent.change(box, { target: { value: then } });
    await act(async () => fail(new Error('503')));
    return box;
  }

  it('gives the text back', async () => {
    const box = await refuse();
    await waitFor(() => expect(box).toHaveValue('/compact keep the admin notes'));
  });

  it('does not overwrite what was typed since', async () => {
    expect(await refuse('something else')).toHaveValue('something else');
  });
});

describe('a request to compact in the chat', () => {
  const push = (text: object, id: string) => ({
    id, ts: new Date().toISOString(), runId: RUN, source: 'operator', type: 'compaction' as const, text: JSON.stringify(text),
  });

  it('shows what was asked and why nothing happened', async () => {
    const history = h.client.events.sessionHistory;
    h.client.events.sessionHistory = async (id, q) => [
      ...(await history(id, q)),
      push({ state: 'requested', agent: 'orchestrator', focus: 'the admin notes' }, 'q1'),
      push({ state: 'skipped', agent: 'orchestrator', text: 'nothing to compact yet: the conversation is still short' }, 'q2'),
    ];
    show(<ChatPanel />);
    expect(await screen.findByText('/compact the admin notes')).toBeInTheDocument();
    expect(screen.getByText('Nothing to compact yet: the conversation is still short')).toBeInTheDocument();
  });

  it('appears in the chat as soon as it is sent', async () => {
    show(<ChatPanel />);
    await meter();
    const box = screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box, { target: { value: '/compact the login notes' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(await screen.findByText('/compact the login notes', { selector: 'div' })).toBeInTheDocument();
  });
});

describe('the total of a run whose agents have no usage on record', () => {
  const old = { id: 'a', runId: 'r', name: 'orchestrator', role: 'root', status: 'done', action: '', calls: 1 } as Agent;

  it('is still shown', () => {
    render(<SpendLine root={old} executors={[]} run={{ tokens: 5000, costUsd: 0.4 } as Run} />);
    const totals = screen.getByLabelText('Tokens and cost of this run');
    expect(within(totals).getAllByRole('term').map((t) => t.textContent)).toEqual(['Run']);
    expect(within(totals).getByText('Run').nextElementSibling).toHaveTextContent('5K');
  });

  it('is left out when the run used nothing', () => {
    render(<SpendLine root={old} executors={[]} run={{ tokens: 0, costUsd: 0 } as Run} />);
    expect(screen.queryByLabelText('Tokens and cost of this run')).not.toBeInTheDocument();
  });
});

describe('a compaction from before the first message of a run', () => {
  const message = (id: string, runId: string, ts: string) => ({ id, runId, ts, role: 'assistant', text: id }) as ChatMessage;
  const note = (id: string, ts: string) => ({ id, runId: 'r2', ts, asked: '' });
  const order = (rows: ReturnType<typeof withCompactions>) =>
    rows.map((r) => (r.kind === 'compaction' ? r.note.id : r.kind === 'message' ? r.message.id : r.kind));

  it('stands above that message, under the heading of its run', () => {
    const thread = threadRows(
      [message('m1', 'r1', '2026-01-01T10:00:00Z'), message('m2', 'r2', '2026-01-01T11:00:00Z')],
      [],
    );
    const rows = withCompactions(thread, [
      note('c1', '2026-01-01T10:50:00Z'), note('c2', '2026-01-01T10:55:00Z'), note('c3', '2026-01-01T11:05:00Z'),
    ]);
    expect(order(rows)).toEqual(['m1', 'c1', 'c2', 'm2', 'c3']);
    expect(rows.map((r) => r.kind !== 'empty' && r.divider)).toEqual([true, true, false, false, false]);
  });
});

describe('a compaction refused after moving to another session', () => {
  it('gives the text back to the session that asked', async () => {
    let fail: (e: Error) => void = () => undefined;
    vi.spyOn(h.client.runs, 'compact').mockImplementation(() => new Promise((_, reject) => (fail = reject)));
    show(<ChatPanel />);
    await meter();
    const box = () => screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box(), { target: { value: '/compact keep the admin notes' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    await waitFor(() => expect(h.client.runs.compact).toHaveBeenCalled());
    const other = (await h.client.sessions.list()).find((s) => s.id !== 'ses-acme')!;
    act(() => useUI.setState({ activeSessionId: other.id }));
    await act(async () => fail(new Error('503')));
    expect(box()).toHaveValue('');
    act(() => useUI.setState({ activeSessionId: 'ses-acme' }));
    await waitFor(() => expect(box()).toHaveValue('/compact keep the admin notes'));
  });
});

describe('a compaction refused after the chat was closed', () => {
  async function ask() {
    let fail: (e: Error) => void = () => undefined;
    vi.spyOn(h.client.runs, 'compact').mockImplementation(() => new Promise((_, reject) => (fail = reject)));
    const view = show(<ChatPanel />);
    await meter();
    const box = screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box, { target: { value: '/compact keep the admin notes' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(h.client.runs.compact).toHaveBeenCalled());
    view.unmount();
    return () => act(async () => fail(new Error('503')));
  }

  it('keeps the text for the session that asked', async () => {
    const refuse = await ask();
    await refuse();
    expect(readDraft('ses-acme')).toBe('/compact keep the admin notes');
  });

  it('keeps newer text', async () => {
    const refuse = await ask();
    useChatDrafts.getState().setDraft('ses-acme', 'something else');
    await refuse();
    expect(readDraft('ses-acme')).toBe('something else');
  });

  it('shows the text when the chat was opened again before the answer', async () => {
    const refuse = await ask();
    show(<ChatPanel />);
    await meter();
    await refuse();
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Message' })).toHaveValue('/compact keep the admin notes'));
  });
});
