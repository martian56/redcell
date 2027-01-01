import type { EmbeddingChoice, EmbeddingOption } from '@redcell/api-client';
import { useEmbeddings } from '@/features/hooks';
import { Combobox } from '@/components/ui/Combobox';
import { SelectTrigger } from '@/components/ui/fields';
import { modelMetaText } from '@/lib/modelMeta';

const AUTO: EmbeddingOption = { provider: '@auto', providerLabel: 'The local model, no API key needed', model: '' };
const LOCAL: EmbeddingOption = { provider: '@local', providerLabel: 'Runs on this server', model: '' };

function meta(m: EmbeddingOption): string {
  return [modelMetaText(m), m.dimension ? `${m.dimension} dimensions` : 'dimension unknown'].join(', ');
}

export function EmbeddingModel({
  choice,
  onChange,
  saving,
  onSave,
}: {
  choice: EmbeddingChoice | undefined;
  onChange: (next: EmbeddingChoice) => void;
  saving: boolean;
  onSave: () => void;
}) {
  const { data: status } = useEmbeddings();
  const mode = choice?.mode ?? 'automatic';
  const options = status?.options ?? [];
  const picked: EmbeddingOption =
    mode === 'provider'
      ? (options.find((o) => o.provider === choice?.provider && o.model === choice?.model) ?? {
          provider: choice?.provider ?? '',
          providerLabel: choice?.provider ?? '',
          model: choice?.model ?? '',
        })
      : mode === 'local'
        ? LOCAL
        : AUTO;
  const model = mode === 'provider' ? picked : status?.local;
  const saved = status?.configured;
  const unchanged =
    saved?.mode === mode &&
    (mode !== 'provider' || (saved.provider === choice?.provider && saved.model === choice?.model));
  const name = (m: EmbeddingOption) => (m.model ? m.model : m.provider === LOCAL.provider ? 'Local' : 'Automatic');
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="card-h">
        <h3>Embedding model</h3>
      </div>
      <div className="card-b">
        <p className="fd" style={{ marginBottom: 6 }}>
          Lets runs and the Knowledge page find entries by meaning. The local model is free and keeps the text on
          this server. A provider model gets the text of every entry and search.
        </p>
        <div className="formrow flex-wrap">
          <div className="min-w-0 flex-1 basis-56">
            <div className="ft">Knowledge search</div>
            {model ? (
              <div className="fd" style={{ overflowWrap: 'anywhere' }}>
                {model.model} ({meta(model)})
              </div>
            ) : null}
            {status && unchanged && !status.available ? (
              <div className="fd" style={{ color: 'var(--color-med)' }}>
                Not usable right now: {status.reason}. Entries are matched by keywords.
              </div>
            ) : null}
            {status && !unchanged ? (
              <div className="fd">After saving, entries made with another model are indexed again.</div>
            ) : null}
          </div>
          <div className="w-full md:w-72">
            <Combobox
              block
              label="Knowledge search"
              items={[AUTO, LOCAL, ...options]}
              current={picked}
              getKey={(m) => `${m.provider}:${m.model}`}
              getLabel={name}
              getSublabel={(m) => m.providerLabel}
              getMeta={(m) => (m.model ? meta(m) : '')}
              minWidth={320}
              placeholder="Search models…"
              onSelect={(m) => {
                if (m.model) onChange({ mode: 'provider', provider: m.provider, model: m.model });
                else onChange({ mode: m.provider === LOCAL.provider ? 'local' : 'automatic' });
              }}
              trigger={<SelectTrigger>{name(picked)}</SelectTrigger>}
            />
          </div>
        </div>
        <button type="button" className="btn pri" style={{ marginTop: 14 }} disabled={saving} aria-busy={saving} onClick={onSave}>
          Save
        </button>
      </div>
    </div>
  );
}
