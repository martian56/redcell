import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type ChatCard, type Session } from '@redcell/api-client';
import { SettingsCard } from './SettingsCard';
import { valuesOf } from './fields';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

function renderCard(session: Session, changed: Extract<ChatCard, { type: 'settings' }>['changed'] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const card: Extract<ChatCard, { type: 'settings' }> = {
    type: 'settings',
    values: valuesOf(session),
    changed,
  };
  return render(
    <QueryClientProvider client={qc}>
      <SettingsCard
        card={card}
        session={session}
        latest
        starting={false}
        onStart={() => undefined}
        onKeepPlanning={() => undefined}
      />
    </QueryClientProvider>,
  );
}

describe('SettingsCard exclusions', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  it('displays exclusions alongside scope and targets and marks them when changed', async () => {
    const session = await h.client.sessions.create({
      name: 'Acme',
      client: 'Acme',
      kind: 'network',
      scope: ['*.example.com'],
      targets: ['https://app.example.com'],
      exclusions: ['admin.example.com:8443', '10.0.0.5'],
    });
    renderCard(session, ['exclusions']);
    expect(screen.getByText('Exclusions')).toBeInTheDocument();
    expect(screen.getByText('admin.example.com:8443, 10.0.0.5')).toBeInTheDocument();
    expect(screen.getByText('(changed)')).toBeInTheDocument();
  });

  it('lets the operator edit exclusions inline on the chat settings card', async () => {
    const session = await h.client.sessions.create({
      name: 'Acme',
      client: 'Acme',
      kind: 'network',
      scope: ['*.example.com'],
      targets: ['https://app.example.com'],
      exclusions: ['admin.example.com'],
    });
    const updateSpy = vi.spyOn(h.client.sessions, 'update');
    renderCard(session);
    fireEvent.click(screen.getByRole('button', { name: 'Edit exclusions: admin.example.com' }));
    const editor = screen.getByRole('textbox', { name: 'Exclusions' });
    fireEvent.change(editor, { target: { value: 'admin.example.com:8443\npayroll' } });
    fireEvent.blur(editor);
    await waitFor(() =>
      expect(updateSpy).toHaveBeenCalledWith(session.id, { exclusions: ['admin.example.com:8443', 'payroll'] }),
    );
  });

  it('hides exclusions on code and mobile sessions like scope and targets', async () => {
    const code = await h.client.sessions.create({
      name: 'Repo',
      client: 'Acme',
      kind: 'code',
      source: 'https://github.com/acme/app',
      scope: [],
      targets: [],
      exclusions: [],
    });
    const { unmount } = renderCard(code);
    expect(screen.queryByText('Exclusions')).not.toBeInTheDocument();
    unmount();

    const mobile = await h.client.sessions.create({
      name: 'App',
      client: 'Acme',
      kind: 'mobile',
      scope: [],
      targets: [],
      exclusions: [],
    });
    renderCard(mobile);
    expect(screen.queryByText('Exclusions')).not.toBeInTheDocument();
  });
});

describe('SettingsCard accessible names', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  it('includes current values in edit button names for screen readers', async () => {
    const session = await h.client.sessions.create({
      name: 'Acme External',
      client: 'Acme',
      kind: 'network',
      scope: ['*.example.com'],
      targets: ['https://app.example.com'],
      exclusions: [],
      roe: '',
      provider: 'openai',
      model: 'test-model',
    });
    renderCard(session);
    expect(screen.getByRole('button', { name: 'Edit scope: *.example.com' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit targets: https://app.example.com' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit name: Acme External' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Edit model: test-model/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit rules of engagement: Not set' })).toBeInTheDocument();
  });
});

describe('SettingsCard focus', () => {
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
  });

  const open = async (label: RegExp) => {
    const session = await h.client.sessions.create({
      name: 'Acme', client: 'Acme', kind: 'network', scope: ['*.example.com'], targets: ['https://app.example.com'],
    });
    renderCard(session);
    const button = screen.getByRole('button', { name: label });
    button.focus();
    fireEvent.click(button);
  };

  it.each(['Enter', 'Escape'])('returns to the row button after %s', async (key) => {
    await open(/^Edit name: /);
    const editor = screen.getByRole('textbox', { name: 'Name' });
    expect(editor).toHaveFocus();
    fireEvent.keyDown(editor, { key });
    expect(screen.getByRole('button', { name: /^Edit name: / })).toHaveFocus();
  });

  it('focuses the dropdown of the server row when it opens', async () => {
    await open(/^Edit execution server: /);
    expect(document.querySelector('[data-editor="serverId"] button')).toHaveFocus();
  });

  it('returns to the row button after Done', async () => {
    await open(/^Edit egress: /);
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.getByRole('button', { name: /^Edit egress: / })).toHaveFocus();
  });

  it('leaves the focus alone when you click somewhere else', async () => {
    await open(/^Edit name: /);
    const elsewhere = screen.getByRole('button', { name: 'Keep planning' });
    act(() => elsewhere.focus());
    expect(screen.getByRole('button', { name: /^Edit name: / })).toBeInTheDocument();
    expect(elsewhere).toHaveFocus();
  });
});
