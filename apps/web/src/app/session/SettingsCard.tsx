import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { ChatCard, Session, SessionSettingsValues, SettingsField } from '@redcell/api-client';
import { useFiles, useUpdateSession } from '@/features/hooks';
import { ModelFactsLine } from '@/features/ModelFacts';
import { Select } from '@/components/ui/Dropdown';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { cn } from '@/lib/cn';
import {
  AdditionalHosts,
  EgressNote,
  FIELD_LABELS,
  INTERCEPTION_OPTIONS,
  ModelSelect,
  NOISE_OPTIONS,
  Seg,
  egressText,
  lines,
  modelText,
  startBlocker,
  summaryLine,
  toUpdate,
  useSettingsLookups,
  valuesOf,
  type SettingsLookups,
} from './fields';
import { KIND_OPTIONS } from '@/lib/sessionKinds';

type EditKey = SettingsField | 'egress';

const LONG_TEXT = 280;

function listText(items: string[]): string {
  if (!items.length) return 'Not set';
  if (items.length <= 3) return items.join(', ');
  return `${items.slice(0, 3).join(', ')} and ${items.length - 3} more`;
}

function TextEditor({
  value,
  multiline,
  mono,
  onCommit,
  onCancel,
  onKeyClose,
  label,
}: {
  value: string;
  multiline?: boolean;
  mono?: boolean;
  onCommit: (v: string) => void;
  onCancel: () => void;
  onKeyClose: () => void;
  label: string;
}) {
  const [text, setText] = useState(value);
  const done = () => (text === value ? onCancel() : onCommit(text));
  const common = {
    'aria-label': label,
    autoFocus: true,
    value: text,
    onBlur: done,
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onKeyClose();
        onCancel();
      } else if (e.key === 'Enter' && (!multiline || e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        onKeyClose();
        done();
      }
    },
  };
  return multiline ? (
    <textarea className={cn('textarea', mono && 'mono')} rows={3} onChange={(e) => setText(e.target.value)} {...common} />
  ) : (
    <input className={cn('input', mono && 'mono')} onChange={(e) => setText(e.target.value)} {...common} />
  );
}

function Row({
  name,
  label,
  changed,
  display,
  editing,
  onEdit,
  editor,
  readOnly,
  after,
}: {
  name?: EditKey;
  label: string;
  changed: boolean;
  display: ReactNode;
  editing: boolean;
  onEdit: () => void;
  editor: ReactNode;
  readOnly?: boolean;
  after?: ReactNode;
}) {
  return (
    <div className="grid grid-cols-[132px_minmax(0,1fr)] items-start gap-3 py-1.5 phone:grid-cols-1 phone:gap-1">
      <span className={cn('pt-[3px] text-[12px]', changed ? 'text-accent' : 'text-faint')}>
        {label}
        {changed ? <span className="sr-only"> (changed)</span> : null}
      </span>
      {editing ? (
        <div className="min-w-0" data-editor={name}>{editor}</div>
      ) : readOnly ? (
        <span className="min-w-0 break-words text-[13px] text-text">{display}</span>
      ) : (
        <div className="min-w-0">
          <button
            type="button"
            data-edit={name}
            className="block w-full min-w-0 rounded-md px-1.5 py-0.5 -mx-1.5 text-left text-[13px] text-text transition-colors hover:bg-elev"
            onClick={onEdit}
          >
            <span className="sr-only">Edit {label.toLowerCase()}:</span>{' '}
            <span className="break-words">{display}</span>
          </button>
          {after}
        </div>
      )}
    </div>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="border-t border-border pt-2.5 first:border-t-0 first:pt-0">
      <div className="label mb-1">{title}</div>
      {children}
    </div>
  );
}

function CardRows({
  session,
  values,
  changed,
  lookups,
}: {
  session: Session;
  values: SessionSettingsValues;
  changed: SettingsField[];
  lookups: SettingsLookups;
}) {
  const update = useUpdateSession();
  const { data: files } = useFiles(session.id);
  const [editing, setEditing] = useState<EditKey | null>(null);
  const appFiles = (files ?? []).filter((f) => f.kind === 'assessment').map((f) => f.filename);

  const rows = useRef<HTMLDivElement>(null);
  const returnTo = useRef<EditKey | null>(null);
  const returnFocus = () => {
    returnTo.current = editing;
  };
  const close = () => {
    returnFocus();
    setEditing(null);
  };

  useEffect(() => {
    const target = returnTo.current;
    returnTo.current = null;
    if (editing) {
      const editor = rows.current?.querySelector(`[data-editor="${editing}"]`);
      if (editor && !editor.contains(document.activeElement)) {
        editor.querySelector<HTMLElement>('input:not(:disabled), textarea, button:not(:disabled)')?.focus();
      }
    } else if (target) {
      rows.current?.querySelector<HTMLElement>(`[data-edit="${target}"]`)?.focus();
    }
  }, [editing]);

  const commit = (patch: Partial<SessionSettingsValues>, keepOpen = false) => {
    if (!keepOpen) setEditing(null);
    update.mutate(
      { id: session.id, input: toUpdate(patch) },
      { onError: (err) => toast(errorDetail(err) ?? 'That change could not be saved.', 'error') },
    );
  };

  const [expanded, setExpanded] = useState<SettingsField[]>([]);
  const row = (key: SettingsField, display: ReactNode, editor: ReactNode, readOnly = false, after?: ReactNode) => (
    <Row
      key={key}
      name={key}
      label={FIELD_LABELS[key]}
      changed={changed.includes(key)}
      display={display}
      editing={editing === key}
      onEdit={() => setEditing(key)}
      editor={editor}
      readOnly={readOnly}
      after={after}
    />
  );
  const text = (key: 'name' | 'client' | 'source' | 'roe' | 'brief', multiline = false, mono = false) => {
    const value = values[key];
    const long = multiline && (value.length > LONG_TEXT || value.split('\n').length > 4);
    const open = expanded.includes(key);
    return row(
      key,
      long ? (
        <span className={cn('block whitespace-pre-wrap', !open && 'line-clamp-4')}>{value}</span>
      ) : (
        value || 'Not set'
      ),
      <TextEditor
        label={FIELD_LABELS[key]}
        value={values[key]}
        multiline={multiline}
        mono={mono}
        onCancel={() => setEditing(null)}
        onKeyClose={returnFocus}
        onCommit={(v) => commit({ [key]: v.trim() })}
      />,
      false,
      long ? (
        <button
          type="button"
          className="mt-1 text-[12px] text-faint transition-colors hover:text-text"
          onClick={() => setExpanded((xs) => (open ? xs.filter((x) => x !== key) : [...xs, key]))}
        >
          {open ? 'Show less' : 'Show more'}
        </button>
      ) : undefined,
    );
  };
  const list = (key: 'scope' | 'targets' | 'exclusions') =>
    row(
      key,
      <span className="font-mono text-[12px]">{listText(values[key])}</span>,
      <TextEditor
        label={FIELD_LABELS[key]}
        value={values[key].join('\n')}
        multiline
        mono
        onCancel={() => setEditing(null)}
        onKeyClose={returnFocus}
        onCommit={(v) => commit({ [key]: lines(v) })}
      />,
    );
  const seg = <K extends 'kind' | 'noiseProfile' | 'interceptionMode'>(
    key: K,
    options: { value: SessionSettingsValues[K]; label: string }[],
  ) =>
    row(
      key,
      options.find((o) => o.value === values[key])?.label ?? values[key],
      <Seg
        label={FIELD_LABELS[key]}
        value={values[key]}
        options={options}
        onChange={(v) => {
          returnFocus();
          commit(key === 'kind' && v === 'mobile' ? { kind: 'mobile', vpnProfileId: '' } : { [key]: v });
        }}
      />,
    );

  const isCode = values.kind === 'code';
  const isMobile = values.kind === 'mobile';
  const hosts = values.servers.map((x) => `${lookups.serverName(x.serverId)} (${x.role === 'mobile' ? 'mobile device' : 'pivot'})`);

  return (
    <div ref={rows} className="grid gap-2.5">
      <Group title="Target and scope">
        {text('name')}
        {text('client')}
        {seg('kind', KIND_OPTIONS)}
        {isCode ? text('source', false, true) : null}
        {isMobile ? (
          <Row
            label="App binary"
            changed={false}
            display={appFiles.length ? appFiles.join(', ') : 'Add the app with + in the chat'}
            editing={false}
            onEdit={() => undefined}
            editor={null}
            readOnly
          />
        ) : null}
        {!isCode && !isMobile ? list('scope') : null}
        {!isCode && !isMobile ? list('targets') : null}
        {!isCode && !isMobile ? list('exclusions') : null}
      </Group>
      <Group title="Where it runs">
        {row(
          'serverId',
          lookups.serverName(values.serverId),
          <Select
            label="Execution server"
            value={values.serverId}
            options={lookups.serverOptions}
            onChange={(serverId) => {
              returnFocus();
              commit({ serverId });
            }}
          />,
        )}
        <Row
          name="egress"
          label="Egress"
          changed={changed.includes('proxyId') || changed.includes('vpnProfileId')}
          display={egressText(values, lookups)}
          editing={editing === 'egress'}
          onEdit={() => setEditing('egress')}
          editor={
            <div className="grid gap-1.5">
              <Select
                label="Egress proxy"
                value={values.proxyId}
                disabled={!!values.vpnProfileId}
                options={lookups.proxyOptions}
                onChange={(proxyId) => commit(proxyId ? { proxyId, vpnProfileId: '' } : { proxyId }, true)}
              />
              <Select
                label="VPN"
                value={values.vpnProfileId}
                disabled={!!values.proxyId || isMobile}
                options={lookups.vpnOptions}
                onChange={(vpnProfileId) => commit(vpnProfileId ? { vpnProfileId, proxyId: '' } : { vpnProfileId }, true)}
              />
              <EgressNote
                proxyId={values.proxyId}
                vpnProfileId={values.vpnProfileId}
                mobile={isMobile}
                server={lookups.server(values.serverId)}
                local={!values.serverId}
              />
              <button type="button" className="btn sm ghost justify-self-start" onClick={close}>
                Done
              </button>
            </div>
          }
        />
        {row(
          'servers',
          hosts.length ? hosts.join(', ') : 'None',
          <div className="grid gap-1.5">
            <AdditionalHosts
              value={values.servers}
              executionId={values.serverId}
              lookups={lookups}
              onChange={(servers) => commit({ servers }, true)}
            />
            <button type="button" className="btn sm ghost justify-self-start" onClick={close}>
              Done
            </button>
          </div>,
        )}
      </Group>
      <Group title="How it runs">
        {row(
          'model',
          <span className="flex flex-col">
            <span>{modelText(values)}</span>
            <ModelFactsLine provider={values.provider} model={values.model} />
          </span>,
          <ModelSelect
            provider={values.provider}
            model={values.model}
            lookups={lookups}
            onChange={(provider, model) => {
              returnFocus();
              commit({ provider, model });
            }}
          />,
        )}
        {seg('noiseProfile', NOISE_OPTIONS)}
        {seg('interceptionMode', INTERCEPTION_OPTIONS)}
      </Group>
      <Group title="Rules and brief">
        {text('roe', true)}
        {text('brief', true)}
      </Group>
    </div>
  );
}

export function SettingsCard({
  card,
  session,
  latest,
  starting,
  onStart,
  onKeepPlanning,
}: {
  card: Extract<ChatCard, { type: 'settings' }>;
  session: Session | undefined;
  latest: boolean;
  starting: boolean;
  onStart: () => void;
  onKeepPlanning: () => void;
}) {
  const lookups = useSettingsLookups();
  const { data: files } = useFiles(session?.id ?? null);
  if (!latest || !session) {
    return (
      <div className="text-[12.5px] text-faint">
        Settings: {summaryLine(session ? valuesOf(session) : card.values, lookups)}
      </div>
    );
  }
  const values = valuesOf(session);
  const blocker = startBlocker(values, files ? files.some((f) => f.kind === 'assessment') : null);
  return (
    <div className="w-full rounded-xl border border-border bg-panel2 p-4" data-card="settings">
      <CardRows session={session} values={values} changed={card.changed} lookups={lookups} />
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" className="btn pri" disabled={starting || !!blocker} onClick={onStart}>
          Start run
        </button>
        <button type="button" className="btn" onClick={onKeepPlanning}>
          Keep planning
        </button>
        {blocker ? <span className="text-[12px] text-faint">{blocker}</span> : null}
      </div>
    </div>
  );
}

export function StartCard({
  card,
  active,
  starting,
  onStart,
  onKeepPlanning,
}: {
  card: Extract<ChatCard, { type: 'start' }>;
  active: boolean;
  starting: boolean;
  onStart: () => void;
  onKeepPlanning: () => void;
}) {
  const lookups = useSettingsLookups();
  if (!active) {
    return <div className="text-[12.5px] text-faint">Asked to start the run: {card.summary || summaryLine(card.values, lookups)}</div>;
  }
  return (
    <div className="w-full rounded-xl border border-border bg-panel2 p-4" data-card="start">
      <div className="text-[14px] font-medium text-text">Start the run?</div>
      {card.summary ? <p className="mt-1 text-[13px] leading-[1.55] text-muted">{card.summary}</p> : null}
      <p className="mt-2 text-[12px] text-faint">{summaryLine(card.values, lookups)}</p>
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" className="btn pri" disabled={starting} onClick={onStart}>
          Start run
        </button>
        <button type="button" className="btn" onClick={onKeepPlanning}>
          Keep planning
        </button>
      </div>
    </div>
  );
}
