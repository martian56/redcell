import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { AvailableModel, Run, Session } from '@redcell/api-client';

const h = vi.hoisted(() => {
  const models = [
    { provider: 'meta', providerLabel: 'Meta', model: 'meta/muse-ember', inputPrice: null, outputPrice: null, context: null },
    { provider: 'openrouter', providerLabel: 'OpenRouter', model: 'deepseek/deepseek-v4.1-flash-1214:tee', inputPrice: 0.1, outputPrice: 0.5, context: 131072 },
    { provider: 'openai', providerLabel: 'OpenAI', model: 'gpt-5', inputPrice: null, outputPrice: null, context: null },
  ] as AvailableModel[];
  return {
    models,
    loaded: models as AvailableModel[] | undefined,
    ready: [{ id: 'meta', label: 'Meta' }, { id: 'openai', label: 'OpenAI' }, { id: 'openrouter', label: 'OpenRouter' }],
    session: { data: undefined as Partial<Session> | undefined, isPending: false },
    runs: { data: [] as Run[], isPending: false },
    settings: { data: { llm: { provider: 'meta', model: 'meta/muse-ember' } }, isPending: false },
    create: { mutateAsync: vi.fn(async (_input: Record<string, unknown>) => ({ id: 'run-new' })), isPending: false },
  };
});

vi.mock('@/features/hooks', () => ({
  useAvailableModels: () => ({ data: h.loaded }),
  useReadyProviders: () => h.ready,
  useCreateRun: () => h.create,
  useSettings: () => h.settings,
  useSession: () => h.session,
  useRuns: () => h.runs,
}));
vi.mock('./useConsoleRun', () => ({ useOpenRun: () => vi.fn() }));
vi.mock('@/components/ui/toast', () => ({ toast: vi.fn() }));

import { NewRunDialog } from './NewRunDialog';
import { toast } from '@/components/ui/toast';

const dialog = () => <NewRunDialog open onClose={() => undefined} sessionId="ses-1" />;

describe('NewRunDialog name', () => {
  beforeEach(() => {
    h.session = { data: { id: 'ses-1', provider: 'meta', model: 'meta/muse-ember' }, isPending: false };
    h.runs = { data: [], isPending: false };
    h.create.mutateAsync.mockClear();
  });

  it('starts with an empty name and lets the server name the run', async () => {
    render(dialog());
    const name = screen.getByLabelText(/^Name/) as HTMLInputElement;
    expect(name.value).toBe('');
    expect(screen.queryByDisplayValue('Full assessment')).toBeNull();
    const start = screen.getByRole('button', { name: 'Start run' });
    expect(start).toBeEnabled();
    fireEvent.change(screen.getByPlaceholderText(/Focus on auth/), { target: { value: 'Retest the fixes' } });
    fireEvent.click(start);
    await vi.waitFor(() => expect(h.create.mutateAsync).toHaveBeenCalled());
    const sent = h.create.mutateAsync.mock.calls[0]![0];
    expect(sent.name).toBeUndefined();
    expect(sent.instruction).toBe('Retest the fixes');
  });

  it('sends a typed name as typed, trimmed of the edges only', async () => {
    render(dialog());
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: '  Full assessment ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() => expect(h.create.mutateAsync).toHaveBeenCalled());
    expect(h.create.mutateAsync).toHaveBeenCalledWith(expect.objectContaining({ name: 'Full assessment' }));
  });

  it('sends no name when the field holds only spaces', async () => {
    render(dialog());
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: '   ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() => expect(h.create.mutateAsync).toHaveBeenCalled());
    expect(h.create.mutateAsync.mock.calls[0]![0].name).toBeUndefined();
  });
});

describe('NewRunDialog text', () => {
  const at = (sessionId: string, open = true) => (
    <NewRunDialog open={open} onClose={() => undefined} sessionId={sessionId} />
  );
  const name = () => screen.getByLabelText(/^Name/) as HTMLInputElement;
  const instruction = () => screen.getByPlaceholderText(/Focus on auth/) as HTMLTextAreaElement;
  const fill = () => {
    fireEvent.change(name(), { target: { value: 'Retest' } });
    fireEvent.change(instruction(), { target: { value: 'Retest the fixes' } });
  };

  beforeEach(() => {
    h.session = { data: { id: 'ses-1', provider: 'meta', model: 'meta/muse-ember' }, isPending: false };
    h.runs = { data: [], isPending: false };
    h.create.mutateAsync.mockClear();
  });

  it('is empty again after a run was started', async () => {
    const { rerender } = render(at('ses-1'));
    fill();
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() => expect(instruction().value).toBe(''));
    rerender(at('ses-1', false));
    rerender(at('ses-1'));
    expect(name().value).toBe('');
    expect(instruction().value).toBe('');
  });

  it('is empty after switching to another session', () => {
    const { rerender } = render(at('ses-1'));
    fill();
    rerender(at('ses-1', false));
    rerender(at('ses-2', false));
    rerender(at('ses-2'));
    expect(name().value).toBe('');
    expect(instruction().value).toBe('');
  });

  it('is kept when the run could not be started', async () => {
    h.create.mutateAsync.mockRejectedValueOnce(new Error('offline'));
    const { rerender } = render(at('ses-1'));
    fill();
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() => expect(toast).toHaveBeenCalledWith('The run could not start. Try again in a moment.', 'error'));
    rerender(at('ses-1', false));
    rerender(at('ses-1'));
    expect(name().value).toBe('Retest');
    expect(instruction().value).toBe('Retest the fixes');
  });
});

describe('NewRunDialog refusal', () => {
  beforeEach(() => {
    h.session = { data: { id: 'ses-1', provider: 'meta', model: 'meta/muse-ember' }, isPending: false };
    h.runs = { data: [], isPending: false };
    vi.mocked(toast).mockClear();
  });

  it('shows the reason the server gives', async () => {
    h.create.mutateAsync.mockRejectedValueOnce(
      Object.assign(new Error('422 Unprocessable Entity on /runs'), { status: 422, detail: 'Choose a model for this run.' }),
    );
    render(dialog());
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() => expect(toast).toHaveBeenCalledWith('Choose a model for this run.', 'error'));
    expect(toast).toHaveBeenCalledTimes(1);
  });
});

describe('NewRunDialog model', () => {
  beforeEach(() => {
    h.session = { data: { id: 'ses-1', provider: 'openrouter', model: 'deepseek/deepseek-v4.1-flash-1214:tee' }, isPending: false };
    h.runs = { data: [], isPending: false };
    h.create.mutateAsync.mockClear();
  });

  it('starts on the session model, not the settings default, and sends it', async () => {
    render(dialog());
    expect(screen.getByText('deepseek/deepseek-v4.1-flash-1214:tee')).toBeInTheDocument();
    expect(screen.queryByText('meta/muse-ember')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() => expect(h.create.mutateAsync).toHaveBeenCalled());
    expect(h.create.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ sessionId: 'ses-1', model: 'deepseek/deepseek-v4.1-flash-1214:tee', provider: 'openrouter' }),
    );
  });

  it('starts a run on a typed model id', async () => {
    render(dialog());
    fireEvent.click(screen.getByText('deepseek/deepseek-v4.1-flash-1214:tee'));
    fireEvent.change(screen.getByPlaceholderText('Search models…'), { target: { value: 'vendor/text-model' } });
    const offers = screen.getAllByRole('button', { name: /Use "vendor\/text-model"/ });
    expect(offers[0]).toHaveTextContent('OpenRouter');
    expect(offers).toHaveLength(3);
    fireEvent.click(offers[0]!);
    expect(screen.getByText('Not in the catalog. Price and context size are unknown.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Start run' }));
    await vi.waitFor(() =>
      expect(h.create.mutateAsync).toHaveBeenCalledWith(expect.objectContaining({ provider: 'openrouter', model: 'vendor/text-model' })),
    );
  });

  it('shows the real price once the list loads for a model that was typed before', () => {
    h.loaded = undefined;
    const { rerender } = render(dialog());
    fireEvent.click(screen.getByText('select model'));
    fireEvent.change(screen.getByPlaceholderText('Search models…'), { target: { value: 'deepseek/deepseek-v4.1-flash-1214:tee' } });
    const offers = screen.getAllByRole('button', { name: /^Use / });
    fireEvent.click(offers.find((o) => o.textContent?.includes('OpenRouter'))!);
    h.loaded = h.models;
    rerender(dialog());
    expect(screen.getByText('$0.10 in, $0.50 out, 128K context')).toBeInTheDocument();
  });

  it('opens on a session model that is not in the catalog', () => {
    h.session = { data: { id: 'ses-1', provider: 'openai', model: 'text-model' }, isPending: false };
    render(dialog());
    expect(screen.getByText('text-model')).toBeInTheDocument();
    expect(screen.getByText('Not in the catalog. Price and context size are unknown.')).toBeInTheDocument();
  });

  it('waits for the session before picking so the default never flashes in', () => {
    h.session = { data: undefined, isPending: true };
    const { rerender } = render(dialog());
    expect(screen.queryByText('meta/muse-ember')).toBeNull();
    h.session = { data: { id: 'ses-1', provider: 'openrouter', model: 'deepseek/deepseek-v4.1-flash-1214:tee' }, isPending: false };
    rerender(dialog());
    expect(screen.getByText('deepseek/deepseek-v4.1-flash-1214:tee')).toBeInTheDocument();
  });

  it('uses the latest run model when the session has none', () => {
    h.session = { data: { id: 'ses-1' }, isPending: false };
    h.runs = {
      data: [
        { id: 'r1', model: 'meta/muse-ember', provider: 'meta', startedAt: '2026-12-01T00:00:00Z' },
        { id: 'r2', model: 'gpt-5', provider: 'openai', startedAt: '2026-12-02T00:00:00Z' },
      ] as Run[],
      isPending: false,
    };
    render(dialog());
    expect(screen.getByText('gpt-5')).toBeInTheDocument();
  });

  it('falls back to the settings default', () => {
    h.session = { data: { id: 'ses-1' }, isPending: false };
    render(dialog());
    expect(screen.getByText('meta/muse-ember')).toBeInTheDocument();
  });

  it('picks again for the new session when the session changes while open', () => {
    const { rerender } = render(dialog());
    expect(screen.getByText('deepseek/deepseek-v4.1-flash-1214:tee')).toBeInTheDocument();
    h.session = { data: { id: 'ses-2', provider: 'openai', model: 'gpt-5' }, isPending: false };
    rerender(<NewRunDialog open onClose={() => undefined} sessionId="ses-2" />);
    expect(screen.getByText('gpt-5')).toBeInTheDocument();
    expect(screen.queryByText('deepseek/deepseek-v4.1-flash-1214:tee')).toBeNull();
  });

  it('keeps a model chosen by hand while the runs are still loading', () => {
    h.session = { data: { id: 'ses-1' }, isPending: false };
    h.runs = { data: [], isPending: true };
    const { rerender } = render(dialog());
    fireEvent.click(screen.getByText('select model'));
    fireEvent.click(screen.getByRole('button', { name: /gpt-5/ }));
    expect(screen.getByText('gpt-5')).toBeInTheDocument();
    h.runs = {
      data: [{ id: 'r1', model: 'meta/muse-ember', provider: 'meta', startedAt: '2026-12-01T00:00:00Z' }] as Run[],
      isPending: false,
    };
    rerender(dialog());
    expect(screen.getByText('gpt-5')).toBeInTheDocument();
    expect(screen.queryByText('meta/muse-ember')).toBeNull();
  });
});
