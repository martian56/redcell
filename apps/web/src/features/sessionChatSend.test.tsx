import { beforeEach, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import type { ChatMessage } from '@redcell/api-client';

const h = vi.hoisted(() => ({ api: null as unknown }));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));

import { useSessionChat } from './hooks';

const message = (id: string, runId: string) =>
  ({ id, runId, role: 'operator', text: id, ts: '2026-12-01T09:00:00Z' }) as unknown as ChatMessage;

const settle = () => act(async () => new Promise((r) => setTimeout(r, 0)));

let deliver: (m: ChatMessage) => void;
let stored: Record<string, ChatMessage[]>;

beforeEach(() => {
  stored = { 'ses-1': [], 'ses-2': [message('other', 'run-2')] };
  h.api = {
    chat: {
      sessionHistory: async (id: string) => [...stored[id]!],
      history: async () => [],
      subscribe: () => () => undefined,
      send: () => new Promise<ChatMessage>((yes) => (deliver = yes)),
    },
  };
});

function openChat() {
  const view = renderHook(({ s, r }) => useSessionChat(s, r), { initialProps: { s: 'ses-1', r: 'run-1' } });
  return { ...view, ids: () => view.result.current.messages.map((m) => m.id) };
}

it('adds a sent message to the session it was sent from', async () => {
  const chat = openChat();
  await settle();
  act(() => void chat.result.current.send('hello'));
  await act(async () => deliver(message('hello', 'run-1')));
  expect(chat.ids()).toEqual(['hello']);
});

it('keeps a message out of the session opened while it was being sent', async () => {
  const chat = openChat();
  await settle();
  act(() => void chat.result.current.send('hello'));
  chat.rerender({ s: 'ses-2', r: 'run-2' });
  await settle();
  await act(async () => deliver(message('hello', 'run-1')));
  expect(chat.ids()).toEqual(['other']);
});

it('shows the message once after going back to the session it was sent from', async () => {
  const chat = openChat();
  await settle();
  act(() => void chat.result.current.send('hello'));
  chat.rerender({ s: 'ses-2', r: 'run-2' });
  await settle();
  stored['ses-1'] = [message('hello', 'run-1')];
  await act(async () => deliver(message('hello', 'run-1')));
  chat.rerender({ s: 'ses-1', r: 'run-1' });
  await settle();
  expect(chat.ids()).toEqual(['hello']);
});
