import { useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import type { Skill } from '@redcell/api-client';
import { useRemoveSkill, useSaveSkill, useSetSkillEnabled, useSkill, useSkills } from '@/features/hooks';
import { errorDetail, errorStatus } from '@/lib/errors';
import { useIsMobile } from '@/lib/useIsMobile';
import {
  frontmatterName,
  kindsLabel,
  playbookErrorMessage,
  removeAction,
  sourceLabel,
  starterPlaybook,
  stripFrontmatter,
  withFrontmatterName,
} from '@/lib/playbooks';
import { KIND_OPTIONS } from '@/lib/sessionKinds';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { Dialog } from '@/components/ui/Dialog';
import { Icon } from '@/components/ui/Icon';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Markdown } from '@/components/ui/Markdown';
import { Switch } from '@/components/ui/Switch';
import { toast } from '@/components/ui/toast';
import { oneOf, useUrlState } from '@/lib/urlState';
import { PluginsTab } from './PlaybookPlugins';
import { FilterMenu } from './shared';

type EditorState = { mode: 'new' } | { mode: 'edit'; name: string };
type ConfirmState = { skill: Skill; action: 'delete' | 'reset' };

const sameName = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();
const TABS = ['playbooks', 'plugins'] as const;
const KIND_FILTER = ['all', ...KIND_OPTIONS.map((k) => k.value)];

function focusLater(el: HTMLElement | null, fallback?: () => HTMLElement | null) {
  requestAnimationFrame(() => {
    const target = el && el.isConnected ? el : (fallback?.() ?? null);
    target?.focus();
  });
}

const pluginOff = (skill: Skill) => skill.source === 'plugin' && skill.pluginEnabled === false;

function SourceCell({ skill }: { skill: Skill }) {
  return (
    <span className="flex items-center gap-2">
      <span className="meta">{sourceLabel(skill)}</span>
      {skill.overridesBuiltin ? <span className="badge off">Edited</span> : null}
    </span>
  );
}

function EditorForm({
  mode,
  initialName,
  initialBody,
  existing,
  onClose,
  onSaved,
}: {
  mode: 'new' | 'edit';
  initialName: string;
  initialBody: string;
  existing: Skill[];
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const save = useSaveSkill();
  const uid = useId();
  const [name, setName] = useState(initialName);
  const [body, setBody] = useState(initialBody);
  const [error, setError] = useState<string | null>(null);
  const [opened] = useState({ name: initialName, body: initialBody });
  const [confirm, confirmDialog] = useConfirm();

  const requestClose = () => {
    // Escape also reaches this dialog while the question is open.
    if (confirmDialog) return;
    if (name === opened.name && body === opened.body) {
      onClose();
      return;
    }
    confirm({
      title: 'Discard changes',
      body: 'This playbook has changes that are not saved. Closing the editor throws them away.',
      action: 'Discard changes',
      run: onClose,
    });
  };

  const clash = mode === 'new' && name.trim() ? existing.find((s) => sameName(s.name, name.trim())) : undefined;

  const submit = async () => {
    const finalName = name.trim();
    if (!finalName) {
      setError('Give the playbook a name.');
      return;
    }
    const inDoc = frontmatterName(body);
    if (inDoc && !sameName(inDoc, finalName)) {
      setError(`The name in the frontmatter must match the playbook name, "${finalName}".`);
      return;
    }
    setError(null);
    try {
      const saved = await save.mutateAsync({ name: finalName, body });
      toast('Playbook saved', 'success');
      onSaved(saved.name);
    } catch (err) {
      setError(playbookErrorMessage(err, 'Could not save the playbook.'));
      if (errorStatus(err) !== 422) toast('Could not save the playbook', 'error');
    }
  };

  return (
    <>
      <Dialog
        open
        onClose={requestClose}
        title={mode === 'new' ? 'New playbook' : `Edit ${initialName}`}
        width={760}
        footer={
          <>
            <button type="button" className="btn" onClick={requestClose}>
              Cancel
            </button>
            <button type="button" className="btn pri" disabled={save.isPending || !body.trim()} onClick={() => void submit()}>
              {save.isPending ? 'Saving...' : 'Save'}
            </button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          {mode === 'new' ? (
            <div className="field" style={{ marginBottom: 0 }}>
              <label className="label" htmlFor={`${uid}-name`}>
                Name
              </label>
              <input
                id={`${uid}-name`}
                className="input"
                autoFocus
                value={name}
                placeholder="Kerberoasting"
                onChange={(e) => {
                  setName(e.target.value);
                  setBody((b) => withFrontmatterName(b, e.target.value.trim()));
                }}
              />
              {clash ? (
                <span className="hint">
                  {clash.source === 'custom' && !clash.overridesBuiltin
                    ? 'A playbook with this name exists. Saving replaces it.'
                    : 'This name matches an existing playbook. Saving replaces it with your version.'}
                </span>
              ) : null}
            </div>
          ) : null}
          <div className="field" style={{ marginBottom: 0 }}>
            <label className="label" htmlFor={`${uid}-body`}>
              Markdown
            </label>
            <textarea
              id={`${uid}-body`}
              className="textarea mono"
              autoFocus={mode === 'edit'}
              spellCheck={false}
              rows={20}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
            <span className="hint">Frontmatter first, then the guidance the executor reads.</span>
          </div>
          {error ? (
            <div role="alert" className="hint" style={{ color: 'var(--dead)' }}>
              {error}
            </div>
          ) : null}
        </div>
      </Dialog>
      {confirmDialog}
    </>
  );
}

function PlaybookEditor({
  state,
  existing,
  onClose,
  onSaved,
}: {
  state: EditorState;
  existing: Skill[];
  onClose: () => void;
  onSaved: (name: string) => void;
}) {
  const editName = state.mode === 'edit' ? state.name : null;
  const { data: detail, isError } = useSkill(editName);
  if (state.mode === 'new') {
    return (
      <EditorForm
        mode="new"
        initialName=""
        initialBody={starterPlaybook('')}
        existing={existing}
        onClose={onClose}
        onSaved={onSaved}
      />
    );
  }
  if (detail) {
    return (
      <EditorForm
        mode="edit"
        initialName={detail.name}
        initialBody={detail.body}
        existing={existing}
        onClose={onClose}
        onSaved={onSaved}
      />
    );
  }
  return (
    <Dialog open onClose={onClose} title={`Edit ${state.name}`} width={760}>
      <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
        {isError ? 'Could not load this playbook.' : 'Loading...'}
      </div>
    </Dialog>
  );
}

function ConfirmRemove({
  state,
  busy,
  onCancel,
  onConfirm,
}: {
  state: ConfirmState;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const { skill, action } = state;
  const isDelete = action === 'delete';
  const text = isDelete
    ? `Delete "${skill.name}"? This cannot be undone.`
    : skill.source === 'directory'
      ? `Reset "${skill.name}" to the version in the skills folder? Your changes to it are lost and it turns back on.`
      : `Reset "${skill.name}" to how it ships? Your changes to it are lost and it turns back on.`;
  return (
    <Dialog
      open
      onClose={onCancel}
      title={isDelete ? 'Delete playbook' : 'Reset playbook'}
      footer={
        <>
          <button type="button" className="btn" autoFocus onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className="btn danger" disabled={busy} onClick={onConfirm}>
            {isDelete ? 'Delete' : 'Reset'}
          </button>
        </>
      }
    >
      <p className="meta" style={{ margin: 0, lineHeight: 1.55 }}>
        {text}
      </p>
    </Dialog>
  );
}

function PlaybookDetail({
  skill,
  toggling,
  onEdit,
  onToggle,
  onRemove,
}: {
  skill: Skill;
  toggling: boolean;
  onEdit: () => void;
  onToggle: () => void;
  onRemove: (action: 'delete' | 'reset') => void;
}) {
  const { data: detail, isError } = useSkill(skill.name);
  const action = removeAction(skill);
  const body = detail ? stripFrontmatter(detail.body) : '';
  return (
    <>
      <div className="dh">{skill.name}</div>
      <p className="meta" style={{ margin: '0 0 12px', lineHeight: 1.5 }}>
        {skill.description}
      </p>
      <div className="flex flex-wrap gap-2" style={{ marginBottom: 12 }}>
        <button type="button" className="btn sm" onClick={onEdit}>
          Edit
        </button>
        <button type="button" className="btn sm" disabled={toggling || pluginOff(skill)} onClick={onToggle}>
          {skill.enabled ? 'Turn off' : 'Turn on'}
        </button>
        {action ? (
          <button type="button" className="btn sm danger" onClick={() => onRemove(action)}>
            {action === 'delete' ? 'Delete' : skill.source === 'directory' ? 'Reset' : 'Reset to built in'}
          </button>
        ) : null}
      </div>
      <div className="kv">
        <span className="k">Status</span>
        <span className="v" style={{ color: skill.enabled ? 'var(--ok)' : 'var(--tx-4)' }}>
          {skill.enabled ? 'On' : pluginOff(skill) ? 'Off, its plugin is off' : 'Off'}
        </span>
      </div>
      <div className="kv">
        <span className="k">Source</span>
        <span className="v">
          {sourceLabel(skill)}
          {skill.overridesBuiltin ? ', edited' : ''}
        </span>
      </div>
      <div className="kv">
        <span className="k">Kinds</span>
        <span className="v">{kindsLabel(skill.kinds)}</span>
      </div>
      <div className="kv">
        <span className="k">Keywords</span>
        <span className="v">{skill.keywords.length ? skill.keywords.join(', ') : 'None'}</span>
      </div>
      {detail?.tools.length ? (
        <div className="kv">
          <span className="k">Tools</span>
          <span className="v mono">{detail.tools.join(', ')}</span>
        </div>
      ) : null}
      {detail?.publicTargetsOnly ? (
        <div className="kv">
          <span className="k">Targets</span>
          <span className="v">Public only</span>
        </div>
      ) : null}
      <div style={{ marginTop: 14 }}>
        {detail ? (
          body ? (
            <Markdown>{body}</Markdown>
          ) : (
            <div className="meta">This playbook has no guidance text.</div>
          )
        ) : (
          <div className="meta">{isError ? 'Could not load the playbook text.' : 'Loading...'}</div>
        )}
      </div>
    </>
  );
}

export function PlaybooksPage() {
  const [tab, setTab] = useUrlState<(typeof TABS)[number]>('tab', { default: 'playbooks', parse: oneOf(TABS) });
  const tabs = (
    <div className="flex gap-2">
      <button type="button" className={`chip${tab === 'playbooks' ? ' active' : ''}`} aria-pressed={tab === 'playbooks'} onClick={() => setTab('playbooks')}>
        Playbooks
      </button>
      <button type="button" className={`chip${tab === 'plugins' ? ' active' : ''}`} aria-pressed={tab === 'plugins'} onClick={() => setTab('plugins')}>
        Plugins
      </button>
    </div>
  );
  return tab === 'plugins' ? <PluginsTab tabs={tabs} /> : <PlaybooksTab tabs={tabs} />;
}

function PlaybooksTab({ tabs }: { tabs: ReactNode }) {
  const skillsQuery = useSkills();
  const { data: skills, isLoading } = skillsQuery;
  const setEnabled = useSetSkillEnabled();
  const remove = useRemoveSkill();

  const [query, setQuery] = useUrlState<string>('q', { default: '', debounce: 250 });
  const [kind, setKind] = useUrlState<string>('kind', { default: 'all', parse: oneOf(KIND_FILTER), history: 'replace' });
  const [selParam, setSelName] = useUrlState<string>('playbook', { default: '' });
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [confirming, setConfirming] = useState<ConfirmState | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const newBtn = useRef<HTMLButtonElement>(null);
  const tbody = useRef<HTMLTableSectionElement>(null);
  const detailRef = useRef<HTMLDivElement>(null);
  const isMobile = useIsMobile();

  const list = useMemo(() => skills ?? [], [skills]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return list.filter((s) => {
      if (kind !== 'all' && s.kinds.length > 0 && !s.kinds.includes(kind as Skill['kinds'][number])) return false;
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        s.description.toLowerCase().includes(q) ||
        s.keywords.some((k) => k.toLowerCase().includes(q))
      );
    });
  }, [list, query, kind]);

  const sel = filtered.find((s) => sameName(s.name, selParam)) ?? filtered[0] ?? null;

  const firstRow = () => tbody.current?.querySelector<HTMLElement>('tr[data-name]') ?? newBtn.current;

  const openEditor = (state: EditorState) => {
    returnFocus.current = document.activeElement as HTMLElement | null;
    setEditor(state);
  };

  const closeEditor = () => {
    setEditor(null);
    focusLater(returnFocus.current, firstRow);
  };

  const toggle = (s: Skill) => {
    const next = !s.enabled;
    setEnabled.mutate(
      { name: s.name, enabled: next },
      {
        onSuccess: () => toast(next ? 'Playbook turned on' : 'Playbook turned off', 'success'),
        onError: (err) => toast(errorDetail(err) ?? 'Could not change the playbook', 'error'),
      },
    );
  };

  const askRemove = (s: Skill, action: 'delete' | 'reset') => {
    returnFocus.current = document.activeElement as HTMLElement | null;
    setConfirming({ skill: s, action });
  };

  const cancelRemove = () => {
    setConfirming(null);
    focusLater(returnFocus.current, firstRow);
  };

  const confirmRemove = async () => {
    if (!confirming) return;
    const { skill, action } = confirming;
    try {
      await remove.mutateAsync(skill.name);
      toast(action === 'delete' ? 'Playbook deleted' : 'Playbook reset', 'success');
    } catch (err) {
      if (errorStatus(err) === 404) toast('There was nothing to remove', 'info');
      else toast(action === 'delete' ? 'Could not delete the playbook' : 'Could not reset the playbook', 'error');
    }
    setConfirming(null);
    focusLater(returnFocus.current, firstRow);
  };

  const pick = (name: string) => {
    setSelName(name);
    if (isMobile) requestAnimationFrame(() => detailRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }));
  };

  const onRowKey = (e: KeyboardEvent<HTMLTableRowElement>, name: string) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      pick(name);
      return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const rows = Array.from(tbody.current?.querySelectorAll<HTMLElement>('tr[data-name]') ?? []);
      const at = rows.indexOf(e.currentTarget);
      const next = rows[at + (e.key === 'ArrowDown' ? 1 : -1)];
      if (next) {
        next.focus();
        setSelName(next.dataset.name ?? '', 'replace');
      }
    }
  };

  const togglingName = setEnabled.isPending ? setEnabled.variables?.name : undefined;

  return (
    <div className="wrap">
      <div className="filters">
        {tabs}
        <input
          className="input"
          style={{ width: 240 }}
          aria-label="Filter playbooks"
          data-unsaved={false}
          placeholder="Filter playbooks"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <FilterMenu
          prefix="Kind: "
          value={kind}
          onChange={setKind}
          options={[{ value: 'all', label: 'All' }, ...KIND_OPTIONS]}
        />
        <div className="grow" />
        <button ref={newBtn} type="button" className="btn pri sm" onClick={() => openEditor({ mode: 'new' })}>
          <Icon name="plus" />
          New playbook
        </button>
      </div>

      {loadFailed(skillsQuery) ? (
        <div className="card">
          <LoadError what="the playbooks" onRetry={skillsQuery.refetch} />
        </div>
      ) : isLoading ? (
        <div className="card">
          <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
            Loading...
          </div>
        </div>
      ) : list.length === 0 ? (
        <div className="card">
          <div className="meta" style={{ padding: 22, textAlign: 'center' }}>
            <p style={{ margin: '0 0 12px' }}>
              Playbooks are short technique guides the agent loads into its executors when a task matches.
            </p>
            <button type="button" className="btn pri sm" onClick={() => openEditor({ mode: 'new' })}>
              <Icon name="plus" />
              New playbook
            </button>
          </div>
        </div>
      ) : (
        <div className="tri">
          <div className="card">
            <div className="card-b" style={{ padding: '12px 2px 4px' }}>
              <table className="tbl tbl-cards">
                <thead>
                  <tr>
                    <th>Playbook</th>
                    <th style={{ width: 150 }}>Kinds</th>
                    <th style={{ width: 170 }}>Source</th>
                    <th className="tright" style={{ width: 60 }}>
                      On
                    </th>
                  </tr>
                </thead>
                <tbody ref={tbody}>
                  {filtered.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="meta" style={{ padding: 22, textAlign: 'center' }}>
                        No playbooks match.
                      </td>
                    </tr>
                  ) : (
                    filtered.map((s) => {
                      const selected = !!sel && sameName(sel.name, s.name);
                      return (
                        <tr
                          key={s.name}
                          data-name={s.name}
                          className={`row${selected ? ' sel' : ''}${s.enabled ? '' : ' off'}`}
                          tabIndex={0}
                          aria-current={selected ? 'true' : undefined}
                          onClick={() => pick(s.name)}
                          onKeyDown={(e) => onRowKey(e, s.name)}
                        >
                          <td className="pb-main">
                            <div className="name">
                              <span className="nn">{s.name}</span>
                            </div>
                            <div className="meta pb-desc" style={{ marginTop: 1 }}>
                              {s.description}
                            </div>
                          </td>
                          <td className="meta" data-label="Kinds">
                            {kindsLabel(s.kinds)}
                          </td>
                          <td data-label="Source">
                            <SourceCell skill={s} />
                          </td>
                          <td className="tright" data-label="On">
                            <Switch
                              checked={s.enabled}
                              label={s.name}
                              disabled={togglingName === s.name || pluginOff(s)}
                              onChange={() => toggle(s)}
                            />
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
          <div className="detail" ref={detailRef}>
            <div className="card">
              <div className="card-b">
                {sel ? (
                  <PlaybookDetail
                    skill={sel}
                    toggling={togglingName === sel.name}
                    onEdit={() => openEditor({ mode: 'edit', name: sel.name })}
                    onToggle={() => toggle(sel)}
                    onRemove={(action) => askRemove(sel, action)}
                  />
                ) : (
                  <div className="meta" style={{ padding: 10 }}>
                    Select a playbook.
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {editor ? (
        <PlaybookEditor
          state={editor}
          existing={list}
          onClose={closeEditor}
          onSaved={(name) => {
            setEditor(null);
            setSelName(name);
            focusLater(returnFocus.current, firstRow);
          }}
        />
      ) : null}

      {confirming ? (
        <ConfirmRemove
          state={confirming}
          busy={remove.isPending}
          onCancel={cancelRemove}
          onConfirm={() => void confirmRemove()}
        />
      ) : null}
    </div>
  );
}
