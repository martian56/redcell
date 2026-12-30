import { useCallback, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { Plugin, PluginEntry, PluginInput, PluginPreview, PluginSkillPreview, PluginUpdateResult } from '@redcell/api-client';
import {
  useApplyPluginUpdate,
  useInstallPlugin,
  usePluginPreview,
  usePluginUpdateCheck,
  usePlugins,
  useRemovePlugin,
  useSetPluginEnabled,
} from '@/features/hooks';
import { errorDetail } from '@/lib/errors';
import {
  SUGGESTED_PLUGIN,
  capitalize,
  countLabel,
  installable,
  kindPrefix,
  leftOutText,
  pluginSourceLabel,
  pluginVersion,
  shortCommit,
  sizeLabel,
} from '@/lib/plugins';
import { useUrlState, writeUrlParams } from '@/lib/urlState';
import { Checkbox } from '@/components/ui/Checkbox';
import { Combobox } from '@/components/ui/Combobox';
import { Dialog } from '@/components/ui/Dialog';
import { Icon } from '@/components/ui/Icon';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { SelectTrigger, Segmented } from '@/components/ui/fields';
import { Switch } from '@/components/ui/Switch';
import { toast } from '@/components/ui/toast';

const message = (err: unknown, fallback: string) => capitalize(errorDetail(err) ?? fallback);

function ErrorLine({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="hint" style={{ color: 'var(--dead)' }}>
      {children}
    </div>
  );
}

function Loading({ children }: { children: ReactNode }) {
  return (
    <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
      {children}
    </div>
  );
}

function SkillText({ text }: { text: string }) {
  return (
    <pre
      className="mono max-h-[55vh] overflow-auto whitespace-pre-wrap break-words phone:max-h-none phone:overflow-visible"
      style={{ margin: 0, fontSize: 12 }}
    >
      {text}
    </pre>
  );
}

function SkillLine({ name, description, meta, note, onOpen, children }: {
  name: string;
  description?: string;
  meta?: string;
  note?: string | null;
  onOpen?: () => void;
  children?: ReactNode;
}) {
  return (
    <div className="flex items-start gap-3" style={{ padding: '9px 0', borderBottom: '1px solid var(--line-soft)' }}>
      {children}
      <div className="min-w-0 flex-1">
        <div className="name">
          <span className="nn">{name}</span>
        </div>
        {description ? (
          <div className="meta truncate" title={description}>
            {description}
          </div>
        ) : null}
        {meta ? <div className="meta">{meta}</div> : null}
        {note ? <div className="hint">{capitalize(note)}</div> : null}
      </div>
      {onOpen ? (
        <button type="button" className="btn sm ghost" aria-label={`Read ${name}`} onClick={onOpen}>
          Read
        </button>
      ) : null}
    </div>
  );
}

function skillMeta(skill: PluginSkillPreview): string {
  const extra = skill.extraFiles ? `, ${countLabel(skill.extraFiles, 'extra file')} not imported` : '';
  return `${kindPrefix(skill)}${sizeLabel(skill.size)}${extra}`;
}

function SkillChoices({ skills, chosen, onToggle, onOpen }: {
  skills: PluginSkillPreview[];
  chosen: Set<string>;
  onToggle: (skill: PluginSkillPreview) => void;
  onOpen: (skill: PluginSkillPreview) => void;
}) {
  return (
    <>
      {skills.map((skill) => (
        <SkillLine
          key={skill.path}
          name={skill.name}
          description={skill.description}
          meta={skillMeta(skill)}
          note={skill.reason}
          onOpen={skill.body ? () => onOpen(skill) : undefined}
        >
          <span style={{ paddingTop: 2 }}>
            <Checkbox
              label={skill.name}
              checked={chosen.has(skill.path)}
              disabled={!installable(skill)}
              onChange={() => onToggle(skill)}
            />
          </span>
        </SkillLine>
      ))}
    </>
  );
}

const NO_PATHS: Set<string> = new Set();

function useChoice(initial: PluginSkillPreview[]) {
  const [flips, setFlips] = useState<{ base: Set<string>; paths: Set<string> } | null>(null);
  const base = useMemo(() => new Set(initial.filter(installable).map((s) => s.path)), [initial]);
  const flipped = flips?.base === base ? flips.paths : NO_PATHS;
  const chosen = useMemo(() => {
    const next = new Set(base);
    for (const path of flipped) {
      if (next.has(path)) next.delete(path);
      else next.add(path);
    }
    return next;
  }, [base, flipped]);
  const setFlipped = (paths: Set<string>) => setFlips({ base, paths });
  const toggle = (skill: PluginSkillPreview) =>
    setFlips((prev) => {
      const paths = new Set(prev?.base === base ? prev.paths : NO_PATHS);
      if (!paths.delete(skill.path)) paths.add(skill.path);
      return { base, paths };
    });
  return { chosen, toggle, setFlipped, base };
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <div className="label">{title}</div>
      {children}
    </div>
  );
}

const NO_SKILLS: PluginSkillPreview[] = [];

const shorten = (text: string) => (text.length > 90 ? `${text.slice(0, 90).trimEnd()}...` : text);

function PluginPicker({ data, onPick, onFollow }: {
  data: PluginPreview;
  onPick: (name: string) => void;
  onFollow: (entry: PluginEntry) => void;
}) {
  const here = data.entries.filter((e) => !e.source && !e.note);
  const elsewhere = data.entries.filter((e) => e.source || e.note);
  return (
    <>
      {here.length ? (
        <div className="field" style={{ marginBottom: 0 }}>
          <span className="label">Plugin</span>
          <Combobox
            block
            items={here}
            current={here.find((e) => e.name === data.entry)}
            getKey={(e) => e.name}
            getLabel={(e) => e.name}
            getSublabel={(e) => shorten(e.description)}
            minWidth={320}
            placeholder="Search plugins"
            onSelect={(e) => onPick(e.name)}
            trigger={<SelectTrigger>{data.entry || 'Choose a plugin'}</SelectTrigger>}
          />
          {data.entry ? null : (
            <span className="hint">
              {`This repository lists ${countLabel(data.entries.length, 'plugin')}. Each one is installed on its own.`}
            </span>
          )}
        </div>
      ) : null}
      {!data.entry && elsewhere.length ? (
        <Section title="Other plugins">
          <div className="max-h-[40vh] overflow-y-auto phone:max-h-none phone:overflow-visible">
            {elsewhere.map((e) => (
              <div
                key={e.name}
                className="flex items-start gap-3"
                style={{ padding: '9px 0', borderBottom: '1px solid var(--line-soft)' }}
              >
                <div className="min-w-0 flex-1">
                  <div className="name">
                    <span className="nn">{e.name}</span>
                  </div>
                  {e.description ? (
                    <div className="meta truncate" title={e.description}>
                      {e.description}
                    </div>
                  ) : null}
                  {e.source ? (
                    <button type="button" className="meta underline break-all text-left" onClick={() => onFollow(e)}>
                      {`Preview ${e.source}${e.folder ? `, folder ${e.folder.slice(2)}` : ''}`}
                    </button>
                  ) : (
                    <div className="hint">{capitalize(e.note)}</div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </Section>
      ) : null}
    </>
  );
}

function AddPluginDialog({ onClose }: { onClose: () => void }) {
  const uid = useId();
  const [source, setSource] = useUrlState<string>('source', { default: '' });
  const [pick, setPick] = useUrlState<string>('pick', { default: '' });
  const [open, setOpen] = useUrlState<string>('skill', { default: '' });
  const [draft, setDraft] = useState(source || SUGGESTED_PLUGIN);
  const [file, setFile] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useMemo<PluginInput | null>(() => {
    const plugin = pick ? { plugin: pick } : {};
    return file ? { file, ...plugin } : source ? { source, ...plugin } : null;
  }, [file, source, pick]);
  const preview = usePluginPreview(input);
  const install = useInstallPlugin();
  const data = input && !preview.isError ? preview.data : undefined;
  const { chosen, toggle, setFlipped, base } = useChoice(data?.skills ?? NO_SKILLS);
  const reading = data?.skills.find((s) => s.path === open);

  const choosing = !!data && data.entries.length > 0 && !data.entry;
  const listed = !!data && data.entries.length > 1;

  const choose = (name: string) => {
    setPick(name);
    setFlipped(new Set());
    setError(null);
  };

  const back = () => {
    if (listed && pick) {
      choose('');
      return;
    }
    setFile(null);
    setSource('');
    choose('');
  };

  const follow = (entry: PluginEntry) => {
    setFile(null);
    setDraft(entry.source);
    setSource(entry.source);
    choose(entry.folder);
  };

  const start = () => {
    const next = draft.trim();
    if (!next) return;
    setFlipped(new Set());
    setFile(null);
    if (next === source && !file && !pick) void preview.refetch();
    else setSource(next);
    setPick('');
  };

  const submit = async () => {
    if (!input || !data) return;
    setError(null);
    try {
      const names = data.skills.filter((s) => chosen.has(s.path)).map((s) => s.name);
      const result = await install.mutateAsync({ input, commit: data.commit, skills: names });
      const skipped = result.skipped.length ? `, ${result.skipped.length} skipped` : '';
      toast(`${countLabel(result.installed.length, 'playbook')} installed${skipped}. Turn the plugin on to use them.`, 'success');
      onClose();
    } catch (err) {
      setError(message(err, 'Could not install the plugin.'));
    }
  };

  if (reading) {
    return (
      <Dialog
        open
        onClose={onClose}
        title={reading.name}
        width={760}
        footer={
          <button type="button" className="btn" onClick={() => setOpen('')}>
            Back
          </button>
        }
      >
        <SkillText text={reading.body} />
      </Dialog>
    );
  }

  if (data) {
    const leftOut = leftOutText(data.leftOut);
    const all = base.size > 0 && chosen.size === base.size;
    return (
      <Dialog
        open
        onClose={onClose}
        title={choosing ? 'Choose a plugin' : `Add ${data.name}`}
        width={760}
        footer={
          <>
            <button type="button" className="btn" onClick={back}>
              Back
            </button>
            {choosing ? null : (
              <button
                type="button"
                className="btn pri"
                disabled={install.isPending || chosen.size === 0 || !!data.installedId}
                onClick={() => void submit()}
              >
                {install.isPending ? 'Installing...' : `Install ${countLabel(chosen.size, 'playbook')}`}
              </button>
            )}
          </>
        }
      >
        <div className="flex flex-col gap-3">
          {data.description ? <div className="meta">{data.description}</div> : null}
          <div className="meta">
            {[
              pluginSourceLabel(data.source),
              data.version ? `version ${data.version}` : null,
              `commit ${shortCommit(data.commit)}`,
              data.author ? `by ${data.author}` : null,
              data.license || null,
            ]
              .filter(Boolean)
              .join(' · ')}
          </div>
          {data.format ? <div className="meta">{`Format: ${data.format}`}</div> : null}
          {leftOut ? <div className="meta">{leftOut}</div> : null}
          {listed || choosing ? <PluginPicker data={data} onPick={choose} onFollow={follow} /> : null}
          {data.installedId ? <ErrorLine>This plugin is already installed. Update it, or remove it first.</ErrorLine> : null}
          {choosing ? null : (
            <>
              <div className="flex items-center gap-2">
                <span className="hint flex-1">The agent follows this text as instructions. Read it before you install.</span>
                <button
                  type="button"
                  className="btn sm ghost"
                  disabled={base.size === 0}
                  onClick={() => setFlipped(all ? new Set(base) : new Set())}
                >
                  {all ? 'Clear all' : 'Select all'}
                </button>
              </div>
              <div className="max-h-[45vh] overflow-y-auto phone:max-h-none phone:overflow-visible">
                <SkillChoices skills={data.skills} chosen={chosen} onToggle={toggle} onOpen={(s) => setOpen(s.path)} />
              </div>
            </>
          )}
          {error ? <ErrorLine>{error}</ErrorLine> : null}
        </div>
      </Dialog>
    );
  }

  const busy = !!input && preview.isFetching;
  if (busy && pick) {
    return (
      <Dialog open onClose={onClose} title="Add plugin" width={760}>
        <Loading>Reading the plugin...</Loading>
      </Dialog>
    );
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title="Add plugin"
      width={520}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn pri" disabled={busy || !draft.trim()} onClick={start}>
            {busy ? 'Loading...' : 'Preview'}
          </button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <div className="field" style={{ marginBottom: 0 }}>
          <label className="label" htmlFor={`${uid}-source`}>
            GitHub repository
          </label>
          <input
            id={`${uid}-source`}
            className="input"
            autoFocus
            spellCheck={false}
            value={draft}
            placeholder={SUGGESTED_PLUGIN}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !busy) start();
            }}
          />
          <span className="hint">
            owner/repo, owner/repo@ref or a github.com address.
            {draft.trim() !== SUGGESTED_PLUGIN ? (
              <>
                {' '}
                <button type="button" className="underline" onClick={() => setDraft(SUGGESTED_PLUGIN)}>
                  Use {SUGGESTED_PLUGIN}
                </button>
              </>
            ) : null}
          </span>
        </div>
        <button
          type="button"
          className="btn sm ghost"
          style={{ borderStyle: 'dashed', borderColor: 'var(--line)', justifyContent: 'center', cursor: 'pointer' }}
          onClick={() => fileRef.current?.click()}
        >
          <Icon name="upload" />
          Upload a zip
        </button>
        <input
          ref={fileRef}
          type="file"
          accept=".zip"
          aria-label="Plugin zip"
          style={{ display: 'none' }}
          onChange={(e) => {
            const next = e.target.files?.[0];
            e.target.value = '';
            if (!next) return;
            setSource('');
            choose('');
            setFile(next);
          }}
        />
        {input && preview.isError && !busy ? (
          <ErrorLine>{message(preview.error, 'Could not read this plugin.')}</ErrorLine>
        ) : null}
      </div>
    </Dialog>
  );
}

function skippedText(skipped: PluginUpdateResult['skipped']): string {
  const shown = skipped.slice(0, 3).map((s) => `${s.name}: ${s.reason}`);
  const more = skipped.length - shown.length;
  return [...shown, ...(more ? [`${more} more`] : [])].join('; ');
}

function UpdateReview({ data, onClose }: { data: PluginUpdateResult; onClose: () => void }) {
  const [open, setOpen] = useUrlState<string>('skill', { default: '' });
  const [side, setSide] = useState<'new' | 'current'>('new');
  const [error, setError] = useState<string | null>(null);
  const apply = useApplyPluginUpdate();
  const { chosen, toggle } = useChoice(data.added);
  const { plugin } = data;
  const offered = [...data.added, ...data.available];
  const changed = data.changed.find((s) => s.name === open);
  const fresh = offered.find((s) => s.path === open);
  const newCommit = data.commit !== data.currentCommit;
  const nothing = !newCommit && !data.added.length && !data.changed.length && !data.removed.length;

  const submit = async () => {
    setError(null);
    try {
      const skills = offered.filter((s) => chosen.has(s.path)).map((s) => s.name);
      const { skipped, kept } = await apply.mutateAsync({ id: plugin.id, commit: data.commit, skills });
      const known = new Set(data.kept.map((k) => k.name));
      const notes = [
        ...(skipped.length ? [`Skipped ${skippedText(skipped)}.`] : []),
        ...(kept.some((k) => !known.has(k.name)) ? [`Kept ${skippedText(kept.filter((k) => !known.has(k.name)))}.`] : []),
      ];
      if (notes.length) toast(`Plugin updated. ${notes.join(' ')}`, 'warning');
      else toast('Plugin updated', 'success');
      onClose();
    } catch (err) {
      setError(message(err, 'Could not update the plugin.'));
    }
  };

  if (changed || fresh) {
    return (
      <Dialog
        open
        onClose={onClose}
        title={(changed ?? fresh)!.name}
        width={760}
        footer={
          <button type="button" className="btn" onClick={() => setOpen('')}>
            Back
          </button>
        }
      >
        <div className="flex flex-col gap-3">
          {changed ? (
            <div>
              <Segmented
                value={side}
                options={[
                  { value: 'new', label: 'New text' },
                  { value: 'current', label: 'Current text' },
                ]}
                onChange={setSide}
              />
            </div>
          ) : null}
          <SkillText text={changed ? (side === 'new' ? changed.body : changed.currentBody) : fresh!.body} />
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title={`Update ${plugin.name}`}
      width={760}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>
            {nothing && !data.available.length ? 'Close' : 'Cancel'}
          </button>
          {nothing && !data.available.length ? null : (
            <button
              type="button"
              className="btn pri"
              disabled={apply.isPending || (nothing && chosen.size === 0)}
              onClick={() => void submit()}
            >
              {apply.isPending ? 'Updating...' : 'Apply'}
            </button>
          )}
        </>
      }
    >
      <div className="flex max-h-[60vh] flex-col gap-4 overflow-y-auto phone:max-h-none phone:overflow-visible">
        <div className="meta">
          {newCommit
            ? `Commit ${shortCommit(data.currentCommit)} to ${shortCommit(data.commit)}${data.version ? `, version ${data.version}` : ''}.`
            : 'This plugin is up to date.'}
        </div>
        {data.changed.length ? (
          <Section title="Changed">
            {data.changed.map((s) => (
              <SkillLine key={s.name} name={s.name} description={s.description} onOpen={() => setOpen(s.name)} />
            ))}
          </Section>
        ) : null}
        {data.added.length ? (
          <Section title="New">
            {plugin.enabled ? <div className="hint">New playbooks start off. Turn each one on after the update.</div> : null}
            <SkillChoices skills={data.added} chosen={chosen} onToggle={toggle} onOpen={(s) => setOpen(s.path)} />
          </Section>
        ) : null}
        {data.removed.length ? (
          <Section title="Removed">
            {data.removed.map((name) => (
              <SkillLine key={name} name={name} />
            ))}
          </Section>
        ) : null}
        {data.kept.length ? (
          <Section title="Left as they are">
            {data.kept.map((s) => (
              <SkillLine key={s.name} name={s.name} note={s.reason} />
            ))}
          </Section>
        ) : null}
        {data.available.length ? (
          <Section title="Not installed">
            <SkillChoices skills={data.available} chosen={chosen} onToggle={toggle} onOpen={(s) => setOpen(s.path)} />
          </Section>
        ) : null}
        {error ? <ErrorLine>{error}</ErrorLine> : null}
      </div>
    </Dialog>
  );
}

function UpdateDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const check = usePluginUpdateCheck(id);
  if (check.data) return <UpdateReview data={check.data} onClose={onClose} />;
  return (
    <Dialog open onClose={onClose} title="Update plugin" width={760}>
      {check.isError ? (
        <ErrorLine>{message(check.error, 'Could not check for an update.')}</ErrorLine>
      ) : (
        <Loading>Checking for changes...</Loading>
      )}
    </Dialog>
  );
}

export function PluginsTab({ tabs }: { tabs: ReactNode }) {
  const query = usePlugins();
  const { data: plugins, isLoading } = query;
  const setEnabled = useSetPluginEnabled();
  const remove = useRemovePlugin();
  const location = useLocation();
  const navigate = useNavigate();
  const [adding, setAdding] = useUrlState<string>('add', { default: '' });
  const [updating, setUpdating] = useUrlState<string>('update', { default: '' });
  const [removing, setRemoving] = useState<Plugin | null>(null);
  const list = plugins ?? [];

  const close = useCallback(
    () => writeUrlParams(location, navigate, { add: null, source: null, pick: null, skill: null, update: null }, 'push'),
    [location, navigate],
  );

  const toggle = (plugin: Plugin) => {
    const enabled = !plugin.enabled;
    setEnabled.mutate(
      { id: plugin.id, enabled },
      {
        onSuccess: () => toast(enabled ? 'Plugin turned on' : 'Plugin turned off', 'success'),
        onError: (err) => toast(message(err, 'Could not change the plugin'), 'error'),
      },
    );
  };

  const confirmRemove = async () => {
    if (!removing) return;
    try {
      await remove.mutateAsync(removing.id);
      toast('Plugin removed', 'success');
    } catch (err) {
      toast(message(err, 'Could not remove the plugin'), 'error');
    }
    setRemoving(null);
  };

  return (
    <div className="wrap">
      <div className="filters">
        {tabs}
        <div className="grow" />
        <button type="button" className="btn pri sm" onClick={() => setAdding('1')}>
          <Icon name="plus" />
          Add plugin
        </button>
      </div>
      <div className="card">
        <div className="card-b" style={{ padding: '12px 2px 4px' }}>
          <table className="tbl tbl-cards">
            <thead>
              <tr>
                <th>Plugin</th>
                <th style={{ width: 110 }}>Version</th>
                <th>Source</th>
                <th style={{ width: 90 }}>Playbooks</th>
                <th style={{ width: 170 }} />
                <th className="tright" style={{ width: 60 }}>
                  On
                </th>
              </tr>
            </thead>
            <tbody>
              {loadFailed(query) ? (
                <tr>
                  <td colSpan={6}>
                    <LoadError what="the plugins" onRetry={query.refetch} />
                  </td>
                </tr>
              ) : list.length === 0 ? (
                <tr>
                  <td colSpan={6} className="meta" style={{ padding: 22, textAlign: 'center' }}>
                    {isLoading
                      ? 'Loading...'
                      : 'No plugins yet. A plugin is a set of playbooks kept in a repository.'}
                  </td>
                </tr>
              ) : (
                list.map((p) => (
                  <tr key={p.id}>
                    <td className="pb-main">
                      <div className="name">
                        <span className="nn">{p.name}</span>
                      </div>
                      <div className="meta pb-desc" style={{ marginTop: 1 }}>
                        {p.enabled ? p.description : 'Off. Turn it on to let the agent use its playbooks.'}
                      </div>
                    </td>
                    <td className="meta" data-label="Version">
                      {pluginVersion(p)}
                    </td>
                    <td className="meta" data-label="Source">
                      {pluginSourceLabel(p.source)}
                      {p.entry && p.entry !== p.name ? ` (${p.entry.replace(/^\.\//, '')})` : null}
                    </td>
                    <td className="meta" data-label="Playbooks">
                      {p.skillCount}
                    </td>
                    <td>
                      <div className="flex gap-2">
                        {p.updatable ? (
                          <button type="button" className="btn sm" aria-label={`Update ${p.name}`} onClick={() => setUpdating(p.id)}>
                            Update
                          </button>
                        ) : null}
                        <button type="button" className="btn sm danger" aria-label={`Remove ${p.name}`} onClick={() => setRemoving(p)}>
                          Remove
                        </button>
                      </div>
                    </td>
                    <td className="tright" data-label="On">
                      <Switch
                        checked={p.enabled}
                        label={p.name}
                        disabled={setEnabled.isPending && setEnabled.variables?.id === p.id}
                        onChange={() => toggle(p)}
                      />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {adding ? <AddPluginDialog onClose={close} /> : null}
      {updating && !adding ? <UpdateDialog key={updating} id={updating} onClose={close} /> : null}
      {removing ? (
        <Dialog
          open
          onClose={() => setRemoving(null)}
          title="Remove plugin"
          footer={
            <>
              <button type="button" className="btn" autoFocus onClick={() => setRemoving(null)}>
                Cancel
              </button>
              <button type="button" className="btn danger" disabled={remove.isPending} onClick={() => void confirmRemove()}>
                Remove
              </button>
            </>
          }
        >
          <p className="meta" style={{ margin: 0, lineHeight: 1.55 }}>
            {`Remove "${removing.name}" and its ${countLabel(removing.skillCount, 'playbook')}, including any you edited? This cannot be undone.`}
          </p>
        </Dialog>
      ) : null}
    </div>
  );
}
