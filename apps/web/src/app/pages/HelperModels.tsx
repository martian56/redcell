import type { AvailableModel, HelperStatus, HelperTask, Settings } from '@redcell/api-client';
import { useHelpers, useModelCatalog, useReadyProviders } from '@/features/hooks';
import { Combobox } from '@/components/ui/Combobox';
import { SelectTrigger } from '@/components/ui/fields';
import { ModelFactsLine } from '@/features/ModelFacts';
import { customModels } from '@/lib/customModel';
import { modelMetaText } from '@/lib/modelMeta';

export const HELPER_ROWS: { task: HelperTask; label: string; desc: string }[] = [
  { task: 'see_image', label: 'Images', desc: 'Reads screenshots and pictures when the main model cannot.' },
  { task: 'read_file', label: 'Documents and PDFs', desc: 'Reads PDFs and documents when the main model cannot.' },
  { task: 'hear_audio', label: 'Voice and audio', desc: 'Turns voice messages and audio files into text.' },
  { task: 'watch_video', label: 'Video', desc: 'Describes video files when the main model cannot watch them.' },
  { task: 'speak', label: 'Read aloud', desc: 'Reads assistant messages aloud.' },
];

const AUTO: AvailableModel = { provider: '', providerLabel: 'Picked from your keys', model: '' };
const MAIN: AvailableModel = { provider: '@main', providerLabel: "Send it to the run's own model", model: '' };

export function helperNote(status: HelperStatus | undefined, chosen: boolean): string {
  if (!status) return '';
  if (chosen || status.mainUnknown || !status.available) return status.reason;
  if (status.native) return `${status.effective?.model} handles this itself, so no helper is needed.`;
  return status.reason;
}

export function HelperModels({
  helpers,
  onChange,
  saving,
  onSave,
}: {
  helpers: Settings['llm']['helpers'];
  onChange: (next: NonNullable<Settings['llm']['helpers']>) => void;
  saving: boolean;
  onSave: () => void;
}) {
  const { data: statuses } = useHelpers();
  const { data: catalog } = useModelCatalog();
  const ready = useReadyProviders();
  const current = helpers ?? {};
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="card-h">
        <h3>Helper models</h3>
      </div>
      <div className="card-b">
        <p className="fd" style={{ marginBottom: 6 }}>
          The run&apos;s model stays in charge. When it cannot read an image, a document, audio or video, a
          helper model reads it and passes on what it found. Automatic picks a model from the providers you
          have keys for.
        </p>
        {HELPER_ROWS.map((row) => {
          const status = statuses?.find((s) => s.task === row.task);
          const choice = current[row.task];
          const options = status?.options ?? [];
          const picked = choice?.main
            ? MAIN
            : choice &&
            (options.find((o) => o.provider === choice.provider && o.model === choice.model) ?? {
              provider: choice.provider,
              providerLabel: ready?.find((p) => p.id === choice.provider)?.label ?? choice.provider,
              model: choice.model,
            });
          const auto = status?.effective && !choice ? `Automatic (${status.effective.model})` : 'Automatic';
          return (
            <div className="formrow flex-wrap" key={row.task} data-helper={row.task}>
              <div className="min-w-0 flex-1 basis-56">
                <div className="ft">{row.label}</div>
                <div className="fd">{row.desc}</div>
                {status ? (
                  <div
                    className="fd"
                    style={{ color: status.available && !status.mainUnknown ? undefined : 'var(--color-med)' }}
                  >
                    {helperNote(status, !!choice)}
                  </div>
                ) : null}
                {status?.effective ? (
                  <ModelFactsLine
                    provider={status.effective.provider}
                    model={status.effective.model}
                    className="mt-0.5 block"
                  />
                ) : null}
              </div>
              <div className="w-full md:w-72">
                <Combobox
                  block
                  label={row.label}
                  items={[AUTO, MAIN, ...options]}
                  current={picked || AUTO}
                  getKey={(m) => `${m.provider}:${m.model}`}
                  getLabel={(m) => (m.model ? m.model : m === MAIN ? 'Main model' : 'Automatic')}
                  getSublabel={(m) => m.providerLabel}
                  getMeta={(m) => (m.model ? modelMetaText(m) : '')}
                  minWidth={320}
                  placeholder="Search models…"
                  custom={{
                    items: (text) => customModels(text, options, ready ?? [], choice?.provider),
                    note: (m) =>
                      modelMetaText(catalog?.find((c) => c.provider === m.provider && c.model === m.model) ?? null),
                  }}
                  onSelect={(m) => {
                    const next = { ...current };
                    if (m === MAIN) next[row.task] = { provider: '', model: '', main: true };
                    else if (m.model) next[row.task] = { provider: m.provider, model: m.model };
                    else delete next[row.task];
                    onChange(next);
                  }}
                  trigger={<SelectTrigger>{choice?.main ? 'Main model' : choice ? choice.model : auto}</SelectTrigger>}
                />
              </div>
            </div>
          );
        })}
        <button type="button" className="btn pri" style={{ marginTop: 14 }} disabled={saving} aria-busy={saving} onClick={onSave}>
          Save
        </button>
      </div>
    </div>
  );
}
