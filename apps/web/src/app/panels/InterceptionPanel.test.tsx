import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({
  ui: { activeSessionId: 'ses-1' },
  api: {
    interceptions: {
      listRules: vi.fn(async () => []),
      listEvents: vi.fn(async () => []),
      createRule: vi.fn(),
    },
  },
}));

vi.mock('@/lib/api', () => ({ useApi: () => h.api }));
vi.mock('@/store/ui', () => ({
  useUI: (sel: (s: typeof h.ui) => unknown) => sel(h.ui),
}));

import { InterceptionPanel } from './InterceptionPanel';

const patternInput = () => screen.getByPlaceholderText('e.g. nmap, rm -rf, *.sql');
const toolInput = () => screen.getByPlaceholderText('any');
const addButton = () => screen.getByRole('button', { name: '+ Add rule' });

async function submitRule() {
  const user = userEvent.setup();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <InterceptionPanel />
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
