import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient, type ChatMessage } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';
import { useWorkspace } from '@/store/workspace';

const h = vi.hoisted(() => ({
  client: null as unknown as ApiClient,
  ui: { activeRunId: null as string | null, activeSessionId: null as string | null },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { ChatPanel } from './ChatPanel';

beforeAll(() => {
  Element.prototype.scrollTo = () => undefined;
  configure({ asyncUtilTimeout: 5000 });
});

beforeEach(async () => {
  h.client = createMockClient();
  const session = await h.client.sessions.createDraft({});
  h.ui.activeSessionId = session.id;
  h.ui.activeRunId = session.activeRunId!;
  useToasts.setState({ toasts: [] });
  useWorkspace.getState().freshLayout('planning');
});

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ChatPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function say(text: string) {
  const box = await screen.findByRole('textbox', { name: 'Message' });
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
}

const queue = () => screen.findByRole('region', { name: 'Queued messages' });
const thread = async () =>
  (await h.client.chat.history(h.ui.activeRunId!)).map((m) => (m.role === 'operator' || m.card?.type === 'stopped' ? m.text : 'reply'));

describe('messages sent while the chat is thinking', () => {
  it('lists them above the composer and delivers each after the reply before it', async () => {
    renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    await say('second\nwith more detail');
    await say('third');
    const list = await queue();
    await waitFor(() => expect(within(list).getAllByRole('listitem').map((li) => li.firstChild?.textContent)).toEqual(['second', 'third']));
    expect(list.compareDocumentPosition(document.querySelector('[data-composer]')!)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(screen.getByRole('status')).toHaveTextContent('Thinking');
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Queued messages' })).toBeNull());
    await waitFor(async () =>
      expect(await thread()).toEqual(['first', 'reply', 'second\nwith more detail', 'reply', 'third', 'reply']),
    );
    await waitFor(() => expect(screen.queryByText('Thinking')).toBeNull());
  });

  it('removes one that is no longer wanted', async () => {
    renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    await say('second');
    const remove = await screen.findByRole('button', { name: 'Remove from queue: second' });
    expect(remove).toHaveClass('phone:h-[var(--rc-tap-min)]', 'phone:w-[var(--rc-tap-min)]');
    fireEvent.click(remove);
    await waitFor(() => expect(screen.queryByText('second')).toBeNull());
    await waitFor(async () => expect(await thread()).toEqual(['first', 'reply']));
  });

  it('collapses to one line and stays collapsed after a refresh', async () => {
    const view = renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    await say('second');
    await say('third');
    const toggle = await screen.findByRole('button', { name: 'Queued 2' });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(toggle).toHaveClass('phone:h-[var(--rc-tap-min)]');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('third')).toBeNull();
    view.unmount();
    renderPanel();
    expect(await screen.findByRole('button', { name: /^Queued/ })).toHaveAttribute('aria-expanded', 'false');
  });

  it('sends a queued message now, ahead of the others', async () => {
    renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    await say('second');
    await say('third');
    fireEvent.click(await screen.findByRole('button', { name: 'Send now: third' }));
    await waitFor(async () =>
      expect(await thread()).toEqual(['first', 'Stopped.', 'third', 'reply', 'second', 'reply']),
    );
  });

  it('turns Send into Stop while a reply is on its way and the input is empty', async () => {
    renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    const stop = await screen.findByRole('button', { name: 'Stop reply' });
    const box = screen.getByRole('textbox', { name: 'Message' });
    fireEvent.change(box, { target: { value: 'next' } });
    expect(screen.queryByRole('button', { name: 'Stop reply' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
    fireEvent.change(box, { target: { value: '' } });
    expect(stop).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Stop reply' }));
    expect((await screen.findAllByText('Stopped.')).length).toBeGreaterThan(0);
    await waitFor(() => expect(screen.queryByText('Thinking')).toBeNull());
    expect(screen.getByRole('button', { name: 'Send' })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1200));
    expect(await thread()).toEqual(['first', 'Stopped.']);
  });

  it('keeps Stop until the turn is over, also after the planner has said something', async () => {
    const show = new Set<(m: ChatMessage) => void>();
    const subscribe = h.client.chat.subscribe;
    vi.spyOn(h.client.chat, 'subscribe').mockImplementation((runId, cb, onLink) => {
      show.add(cb);
      return subscribe(runId, cb, onLink);
    });
    const sent: ChatMessage = { id: 'm1', runId: h.ui.activeRunId!, role: 'operator', text: 'first', ts: new Date().toISOString() };
    vi.spyOn(h.client.chat, 'send').mockResolvedValue(sent);
    const inProgress = vi.spyOn(h.client.chat, 'replyInProgress').mockResolvedValue({ messageId: null });
    const stop = vi.spyOn(h.client.chat, 'stopReply').mockResolvedValue(undefined);
    renderPanel();
    await screen.findByText('What are you testing?');
    inProgress.mockResolvedValue({ messageId: 'm1' });
    await say('first');
    await screen.findByRole('button', { name: 'Stop reply' });
    const interim: ChatMessage = { ...sent, id: 'a1', role: 'assistant', text: 'Checking the ports first.', ts: new Date().toISOString() };
    act(() => show.forEach((cb) => cb(interim)));
    expect((await screen.findAllByText('Checking the ports first.')).length).toBeGreaterThan(0);
    await new Promise((r) => setTimeout(r, 300));
    expect(screen.getByRole('status')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Stop reply' }));
    await waitFor(() => expect(stop).toHaveBeenCalledWith(h.ui.activeRunId, 'm1'));
    inProgress.mockResolvedValue({ messageId: null });
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull());
    expect(screen.queryByRole('button', { name: 'Stop reply' })).toBeNull();
  });

  it('offers Stop for a message from another tab once the planner gets to it', async () => {
    const show = new Set<(m: ChatMessage) => void>();
    const subscribe = h.client.chat.subscribe;
    vi.spyOn(h.client.chat, 'subscribe').mockImplementation((runId, cb, onLink) => {
      show.add(cb);
      return subscribe(runId, cb, onLink);
    });
    const inProgress = vi.spyOn(h.client.chat, 'replyInProgress').mockResolvedValue({ messageId: null });
    renderPanel();
    await screen.findByText('What are you testing?');
    const other: ChatMessage = {
      id: 'm1', runId: h.ui.activeRunId!, role: 'operator', text: 'from the other tab', ts: new Date().toISOString(),
    };
    inProgress.mockClear();
    act(() => show.forEach((cb) => cb(other)));
    await waitFor(() => expect(inProgress).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 100));
    expect(screen.queryByRole('button', { name: 'Stop reply' })).toBeNull();
    inProgress.mockResolvedValue({ messageId: 'm1' });
    expect(await screen.findByRole('button', { name: 'Stop reply' })).toBeInTheDocument();
  });

  it('stops only the current step of a live run', async () => {
    h.ui.activeSessionId = 'ses-acme';
    h.ui.activeRunId = 'run-acme-1';
    expect((await h.client.runs.get('run-acme-1')).status).toBe('running');
    renderPanel();
    await screen.findByText(/This is the page after signing in/);
    await say('look at the login');
    fireEvent.click(await screen.findByRole('button', { name: 'Stop current step' }));
    await waitFor(async () => expect(await thread()).toContain('Any running commands were cancelled. The run continues.'));
    expect(screen.getAllByText('Any running commands were cancelled. The run continues.').length).toBeGreaterThan(0);
    expect((await h.client.runs.get('run-acme-1')).status).toBe('running');
  });

  it('stops the reply the server names, also on a run that was resumed meanwhile', async () => {
    h.ui.activeSessionId = 'ses-acme';
    h.ui.activeRunId = 'run-acme-1';
    vi.spyOn(h.client.chat, 'replyInProgress').mockResolvedValue({ messageId: 'm-before-the-resume' });
    const stop = vi.spyOn(h.client.chat, 'stopReply').mockResolvedValue(undefined);
    renderPanel();
    await screen.findByText(/This is the page after signing in/);
    fireEvent.click(await screen.findByRole('button', { name: 'Stop current step' }));
    await waitFor(() => expect(stop).toHaveBeenCalledWith('run-acme-1', 'm-before-the-resume'));
  });

  it('leaves Thinking when there was no reply left to stop', async () => {
    renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    vi.spyOn(h.client.chat, 'stopReply').mockRejectedValue(Object.assign(new Error('409'), { status: 409 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Stop reply' }));
    await waitFor(() => expect(screen.queryByText('Thinking')).toBeNull());
  });

  it('announces how many messages are queued, outside the list', async () => {
    renderPanel();
    await screen.findByText('What are you testing?');
    const status = screen.getByTestId('queue-announcer');
    expect(status).toHaveAttribute('aria-live', 'polite');
    expect(status).toBeEmptyDOMElement();
    await say('first');
    await screen.findByText('first');
    await say('second');
    await waitFor(() => expect(status).toHaveTextContent('1 message queued'));
    expect(await queue()).not.toContainElement(status);
    await say('third');
    await waitFor(() => expect(status).toHaveTextContent('2 messages queued'));
    fireEvent.click(await screen.findByRole('button', { name: 'Remove from queue: third' }));
    await waitFor(() => expect(status).toHaveTextContent('1 message queued'));
    await waitFor(() => expect(status).toHaveTextContent('No messages queued'));
  });

  it('shows a message queued in another tab', async () => {
    const waiting: ChatMessage = {
      id: 'q1', runId: h.ui.activeRunId!, role: 'operator', text: 'from the other tab', ts: new Date().toISOString(), queued: true,
    };
    const load = vi.spyOn(h.client.chat, 'queue').mockResolvedValue([]);
    renderPanel();
    await screen.findByText('What are you testing?');
    await waitFor(() => expect(load).toHaveBeenCalled());
    load.mockResolvedValue([waiting]);
    expect(within(await queue()).getByText('from the other tab')).toBeInTheDocument();
  });

  it('says when the queue could not be loaded and tries again', async () => {
    const load = vi.spyOn(h.client.chat, 'queue').mockRejectedValue(new Error('500'));
    renderPanel();
    const alert = await screen.findByText('Could not load the queued messages.');
    load.mockResolvedValue([]);
    fireEvent.click(within(alert.parentElement!).getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(screen.queryByText('Could not load the queued messages.')).toBeNull());
  });

  it('still shows the queue after a refresh', async () => {
    const view = renderPanel();
    await screen.findByText('What are you testing?');
    await say('first');
    await screen.findByText('first');
    await say('second');
    await queue();
    view.unmount();
    renderPanel();
    expect(within(await queue()).getByText('second')).toBeInTheDocument();
    expect(await screen.findByText('Thinking')).toBeInTheDocument();
  });
});
