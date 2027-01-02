import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';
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
  (await h.client.chat.history(h.ui.activeRunId!)).map((m) => (m.role === 'operator' ? m.text : 'reply'));

describe('messages sent while the chat is thinking', () => {
  it('lists them above the composer and delivers each after the reply before it', async () => {
    renderPanel();
    await say('first');
    await screen.findByText('first');
    await say('second\nwith more detail');
    await say('third');
    const list = await queue();
    await waitFor(() => expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['second', 'third']));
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
    await say('first');
    await screen.findByText('first');
    await say('second');
    const remove = await screen.findByRole('button', { name: 'Remove from queue: second' });
    expect(remove).toHaveClass('phone:h-[var(--rc-tap-min)]', 'phone:w-[var(--rc-tap-min)]');
    fireEvent.click(remove);
    await waitFor(() => expect(screen.queryByText('second')).toBeNull());
    await waitFor(async () => expect(await thread()).toEqual(['first', 'reply']));
  });

  it('still shows the queue after a refresh', async () => {
    const view = renderPanel();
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
