import { useEffect, useRef, useState } from 'react';
import type { AvailableModel } from '@redcell/api-client';
import { useAvailableModels, useCreateRun, useReadyProviders, useRuns, useSession, useSettings } from '@/features/hooks';
import { Button } from '@/components/ui/primitives';
import { Dialog } from '@/components/ui/Dialog';
import { Field, SelectTrigger, TextInput } from '@/components/ui/fields';
import { Combobox } from '@/components/ui/Combobox';
import { toast } from '@/components/ui/toast';
import { errorDetail, runConflictMessage } from '@/lib/errors';
import { useOpenRun } from './useConsoleRun';
import { customModels } from '@/lib/customModel';
import { NOT_IN_CATALOG, modelMetaText } from '@/lib/modelMeta';
import { ModelMeta } from '@/components/ui/ModelMeta';
import { initialRunModel } from '@/lib/runModel';

export function NewRunDialog({
  open,
  onClose,
  sessionId,
}: {
  open: boolean;
  onClose: () => void;
  sessionId: string | null;
}) {
  const openRun = useOpenRun();
  const create = useCreateRun();
  const settingsQuery = useSettings();
  const sessionQuery = useSession(sessionId);
  const runsQuery = useRuns(sessionId);
  const { data: models } = useAvailableModels();
  const ready = useReadyProviders();
  const pickedFor = useRef<{ sessionId: string | null } | null>(null);

  const [name, setName] = useState('');
  const [selected, setSelected] = useState<AvailableModel | null>(null);
  const [instruction, setInstruction] = useState('');
  const [conflict, setConflict] = useState<string | null>(null);

  useEffect(() => {
    if (open) setConflict(null);
  }, [open]);

  useEffect(() => {
    setName('');
    setInstruction('');
  }, [sessionId]);

  const contextPending =
    !ready || settingsQuery.isPending || (!!sessionId && (sessionQuery.isPending || runsQuery.isPending));

  useEffect(() => {
    if (!open) {
      pickedFor.current = null;
      return;
    }
    if (pickedFor.current?.sessionId === sessionId) return;
    if (pickedFor.current) {
      pickedFor.current = null;
      setSelected(null);
    }
    if (!models || contextPending || (models.length === 0 && ready.length === 0)) return;
    pickedFor.current = { sessionId };
    setSelected(initialRunModel(models, sessionQuery.data, runsQuery.data, settingsQuery.data?.llm, ready));
  }, [open, sessionId, models, contextPending, ready, sessionQuery.data, runsQuery.data, settingsQuery.data]);

  const choose = (m: AvailableModel) => {
    pickedFor.current = { sessionId };
    setSelected(m);
  };

  const noModels = models?.length === 0 && ready?.length === 0;
  const listed = models?.find((m) => m.provider === selected?.provider && m.model === selected.model);

  const submit = async () => {
    if (!sessionId || !selected) return;
    setConflict(null);
    try {
      const run = await create.mutateAsync({
        sessionId,
        name: name.trim() || undefined,
        model: selected.model,
        provider: selected.provider,
        instruction,
      });
      openRun(sessionId, run.id);
      setName('');
      setInstruction('');
      onClose();
      toast('Run started', 'success');
    } catch (err) {
      const msg = runConflictMessage(err);
      if (msg) setConflict(msg);
      else toast(errorDetail(err) ?? 'The run could not start. Try again in a moment.', 'error');
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New run"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={create.isPending || !selected} onClick={submit}>
            Start run
          </Button>
        </>
      }
    >
      <div className="grid gap-3.5">
        <Field label="Name" hint="Optional. Left empty, the run is named from its instruction, or by its number and date.">
          <TextInput value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Model" hint="Only models you have an API key for. Manage keys in Settings.">
          {noModels ? (
            <div className="rounded-[var(--radius)] border border-border2 bg-bg2 px-3 py-2 text-[11px]" style={{ color: 'var(--color-med)' }}>
              No models available. Add an API key for a provider in Settings.
            </div>
          ) : (
            <Combobox
              block
              items={models ?? []}
              current={selected ?? undefined}
              getKey={(m) => `${m.provider}:${m.model}`}
              getLabel={(m) => m.model}
              getSublabel={(m) => m.providerLabel}
              getMeta={modelMetaText}
              minWidth={320}
              placeholder="Search models…"
              custom={{
                items: (text) => customModels(text, models ?? [], ready ?? [], selected?.provider),
                note: () => NOT_IN_CATALOG,
              }}
              onSelect={choose}
              trigger={<SelectTrigger>{selected ? selected.model : 'select model'}</SelectTrigger>}
            />
          )}
          {selected && !noModels ? <ModelMeta facts={listed ?? null} /> : null}
        </Field>
        <Field label="Instruction" hint="Optional. Scope focus, exclusions, objectives.">
          <textarea
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            rows={3}
            placeholder="Focus on auth and injection. No destructive tests."
            className="textarea"
          />
        </Field>
        {conflict ? (
          <div role="alert" className="rounded-[var(--radius)] border border-crit bg-panel2 px-3 py-2 text-[11px] text-crit">
            {conflict}
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}
