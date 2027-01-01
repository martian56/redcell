import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import type { ProviderCatalogEntry, Settings } from '@redcell/api-client';
import {
  useCapabilities,
  useClearNgrokToken,
  useModelCatalog,
  useNgrokStatus,
  useProviderKeys,
  useProviders,
  useRemoveProviderKey,
  useSaveSettings,
  useSetNgrokToken,
  useSetProviderKey,
  useSettings,
} from '@/features/hooks';
import { Spinner } from '@/components/ui/primitives';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Dialog } from '@/components/ui/Dialog';
import { Combobox } from '@/components/ui/Combobox';
import { SelectTrigger } from '@/components/ui/fields';
import { toast } from '@/components/ui/toast';
import { Switch } from '@/components/ui/Switch';
import { useUI } from '@/store/ui';
import { oneOf, useUrlState } from '@/lib/urlState';
import { notifyPermission, requestNotifyPermission, type NotifyPermission } from '@/lib/notify';
import { EmbeddingModel } from './EmbeddingModel';
import { HelperModels } from './HelperModels';
import { ContextLimits } from './ContextLimits';
import { ReadAloudCard } from '../panels/chat/ReadAloudControls';
import { ModelFactsLine } from '@/features/ModelFacts';
import { customModelId } from '@/lib/customModel';
import { errorDetail } from '@/lib/errors';
import { followUntouched } from '@/lib/followUntouched';
import { setLeaveGuard } from '@/lib/leaveGuard';
import { NOT_IN_CATALOG, modelMetaText } from '@/lib/modelMeta';

const TAB_IDS = ['providers', 'execution', 'scope', 'branding', 'notifications', 'integrations'] as const;
type Tab = (typeof TAB_IDS)[number];

const TABS: { id: Tab; label: string }[] = [
  { id: 'providers', label: 'Providers & keys' },
  { id: 'execution', label: 'Execution' },
  { id: 'scope', label: 'Scope guardrails' },
  { id: 'branding', label: 'Report branding' },
  { id: 'notifications', label: 'Notifications' },
  { id: 'integrations', label: 'Integrations' },
];

const NOTIF_CATEGORIES: { key: keyof Settings['notifications']; label: string; desc: string }[] = [
  {
    key: 'operatorQuestions',
    label: 'Run waiting for you',
    desc: 'When a run asks you a question or waits for your approval.',
  },
  { key: 'runFinished', label: 'Run finished', desc: 'When a run completes.' },
  { key: 'runFailed', label: 'Run failed or stopped', desc: 'When a run fails or is stopped.' },
  {
    key: 'criticalFindings',
    label: 'Critical & high findings',
    desc: 'When a new critical or high severity finding is recorded.',
  },
  { key: 'reportReady', label: 'Report ready', desc: 'When a report finishes generating.' },
  { key: 'infra', label: 'Infrastructure health', desc: 'When a server goes offline or a proxy goes dead.' },
  { key: 'updates', label: 'New releases', desc: 'Once for each new REDCELL version.' },
];

export function SettingsPage() {
  const settingsQuery = useSettings();
  const { data: initial } = settingsQuery;
  const providersQuery = useProviders();
  const { data: providers } = providersQuery;
  const { data: keys } = useProviderKeys();
  const { data: catalog } = useModelCatalog();
  const factsOf = (providerId: string, model: string) =>
    catalog?.find((m) => m.provider === providerId && m.model === model);
  const setKey = useSetProviderKey();
  const removeKey = useRemoveProviderKey();
  const save = useSaveSettings();
  const { data: ngrok } = useNgrokStatus();
  const setNgrok = useSetNgrokToken();
  const clearNgrok = useClearNgrokToken();
  const [confirm, confirmDialog] = useConfirm();
  const autoOpenPanels = useUI((s) => s.autoOpenPanels);
  const setAutoOpenPanels = useUI((s) => s.setAutoOpenPanels);
  const [notifPerm, setNotifPerm] = useState<NotifyPermission>(() => notifyPermission());

  const location = useLocation();
  const navigate = useNavigate();
  const [tab, setTab] = useUrlState<Tab>('tab', { default: 'providers', parse: oneOf(TAB_IDS) });

  useEffect(() => {
    setNotifPerm(notifyPermission());
    if (tab !== 'notifications') return;
    const refresh = () => setNotifPerm(notifyPermission());
    window.addEventListener('focus', refresh);
    document.addEventListener('visibilitychange', refresh);
    let permStatus: PermissionStatus | undefined;
    let cancelled = false;
    navigator.permissions
      ?.query({ name: 'notifications' as PermissionName })
      .then((status) => {
        if (cancelled) return;
        permStatus = status;
        status.addEventListener('change', refresh);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      window.removeEventListener('focus', refresh);
      document.removeEventListener('visibilitychange', refresh);
      permStatus?.removeEventListener('change', refresh);
    };
  }, [tab]);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [saved, setSaved] = useState<Settings | null>(null);
  const [keyFor, setKeyFor] = useState<ProviderCatalogEntry | null>(null);
  const [keyInput, setKeyInput] = useState('');
  const [ngrokInput, setNgrokInput] = useState('');

  const unsaved = ngrokInput !== '' || (!!draft && !!saved && JSON.stringify(draft) !== JSON.stringify(saved));
  const lastHistory = useRef({
    url: location.pathname + location.search + location.hash,
    state: window.history.state as unknown,
  });
  const leaving = useRef(false);

  useEffect(() => {
    lastHistory.current = {
      url: location.pathname + location.search + location.hash,
      state: window.history.state as unknown,
    };
  }, [location.key, location.pathname, location.search, location.hash]);

  useEffect(() => {
    if (!unsaved) return;
    const askLeave = (run: () => void) =>
      confirm({
        title: 'Unsaved changes',
        body: 'Your changes on this page have not been saved. Leave without saving?',
        action: 'Leave',
        run,
      });
    const bare = (path: string) => path.replace(/\/+$/, '');
    const isHere = (path: string) => bare(path) === bare(location.pathname);
    const isOtherPage = (to: string) => {
      try {
        const next = new URL(to, window.location.href);
        return next.origin === window.location.origin && !isHere(next.pathname);
      } catch {
        return false;
      }
    };
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const anchor = (e.target instanceof Element ? e.target : null)?.closest('a[href]');
      if (!(anchor instanceof HTMLAnchorElement)) return;
      if ((anchor.target && anchor.target !== '_self') || anchor.hasAttribute('download')) return;
      try {
        const next = new URL(anchor.href, window.location.href);
        if (next.origin !== window.location.origin || isHere(next.pathname)) return;
        e.preventDefault();
        const to = next.pathname + next.search + next.hash;
        askLeave(() => navigate(to));
      } catch {
        return;
      }
    };
    const indexOf = (state: unknown) => (state as { idx?: number } | null)?.idx ?? Number.NaN;
    let restoring = false;
    const onPopState = (e: PopStateEvent) => {
      if (restoring) {
        restoring = false;
        e.stopImmediatePropagation();
        return;
      }
      if (leaving.current) {
        leaving.current = false;
        return;
      }
      if (isHere(window.location.pathname)) {
        lastHistory.current = {
          url: window.location.pathname + window.location.search + window.location.hash,
          state: window.history.state as unknown,
        };
        return;
      }
      e.stopImmediatePropagation();
      const targetIdx = indexOf(window.history.state);
      const steps = targetIdx - indexOf(lastHistory.current.state);
      if (steps) {
        restoring = true;
        window.history.go(-steps);
        askLeave(() => {
          const delta = targetIdx - indexOf(window.history.state);
          if (delta) {
            leaving.current = true;
            window.history.go(delta);
          }
        });
        return;
      }
      const to = window.location.pathname + window.location.search + window.location.hash;
      window.history.pushState(lastHistory.current.state, '', lastHistory.current.url);
      askLeave(() => navigate(to, { replace: true }));
    };
    const clearGuard = setLeaveGuard((to, proceed) => {
      if (!isOtherPage(to)) return false;
      askLeave(proceed);
      return true;
    });
    window.addEventListener('beforeunload', onBeforeUnload);
    document.addEventListener('click', onClick, true);
    window.addEventListener('popstate', onPopState, true);
    return () => {
      clearGuard();
      window.removeEventListener('beforeunload', onBeforeUnload);
      document.removeEventListener('click', onClick, true);
      window.removeEventListener('popstate', onPopState, true);
    };
  }, [unsaved, location.pathname, confirm, navigate]);

  useEffect(() => {
    if (!initial) return;
    setDraft((d) => (d && saved ? followUntouched(saved, d, initial) : structuredClone(initial)));
    setSaved(structuredClone(initial));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  if (loadFailed(settingsQuery) || loadFailed(providersQuery)) {
    const retry = () => Promise.all([settingsQuery.refetch(), providersQuery.refetch()]);
    return (
      <div className="wrap">
        <LoadError what="the settings" onRetry={retry} />
      </div>
    );
  }

  if (!draft || !providers) {
    return (
      <div className="wrap">
        <div className="grid h-40 place-items-center">
          <Spinner />
        </div>
      </div>
    );
  }

  const setLLM = (p: Partial<Settings['llm']>) => setDraft((d) => (d ? { ...d, llm: { ...d.llm, ...p } } : d));
  const setExec = (p: Partial<Settings['execution']>) =>
    setDraft((d) => (d ? { ...d, execution: { ...d.execution, ...p } } : d));
  const setScope = (p: Partial<Settings['scope']>) => setDraft((d) => (d ? { ...d, scope: { ...d.scope, ...p } } : d));
  const setReport = (p: Partial<Settings['report']>) =>
    setDraft((d) => (d ? { ...d, report: { ...d.report, ...p } } : d));
  const setNotif = (p: Partial<Settings['notifications']>) =>
    setDraft((d) => (d ? { ...d, notifications: { ...d.notifications, ...p } } : d));

  const onSave = async () => {
    const before = saved;
    try {
      await save.mutateAsync(draft);
      setSaved((s) => (s === before ? draft : s));
      toast('Settings saved', 'success');
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not save settings', 'error');
    }
  };

  const keyByProvider = new Map((keys ?? []).map((k) => [k.providerId, k]));
  const provider = providers.find((p) => p.id === draft.llm.provider);
  const models = provider?.models ?? [];

  const saveNgrok = async () => {
    const token = ngrokInput.trim();
    if (!token) return;
    try {
      await setNgrok.mutateAsync(token);
      setNgrokInput('');
      toast('ngrok token saved', 'success');
    } catch {
      toast('That does not look like an ngrok auth token', 'error');
    }
  };

  const removeNgrok = async () => {
    try {
      await clearNgrok.mutateAsync();
      toast('ngrok token removed', 'success');
    } catch {
      toast('Could not remove the ngrok token', 'error');
    }
  };

  const askRemoveNgrok = () =>
    confirm({
      title: 'Remove ngrok token',
      body: 'Remove the saved ngrok token? To use ngrok again you have to enter the token again.',
      action: 'Remove',
      run: () => void removeNgrok(),
    });

  const saveKey = async () => {
    if (!keyFor || !keyInput.trim() || !keys) return;
    const apiBase = keys.find((k) => k.providerId === keyFor.id)?.apiBase ?? null;
    try {
      await setKey.mutateAsync({ providerId: keyFor.id, apiKey: keyInput.trim(), apiBase });
      setKeyFor(null);
      setKeyInput('');
      toast(`Key saved for ${keyFor.label}`, 'success');
    } catch {
      toast(`Could not save the key for ${keyFor.label}`, 'error');
    }
  };

  return (
    <div className="wrap" data-unsaved={unsaved}>
      <div className="settings">
        <div className="subnav">
          {TABS.map((t) => (
            <button type="button" key={t.id} className={tab === t.id ? 'on' : ''} aria-pressed={tab === t.id} onClick={() => setTab(t.id)}>
              {t.label}
            </button>
          ))}
        </div>
        <div>
          {unsaved && (
            <div role="status" className="mb-3 flex flex-wrap items-center gap-2">
              <span className="badge warn">
                <span className="hd warn" />
                Unsaved changes
              </span>
              <span className="meta">Save your changes before leaving this page.</span>
            </div>
          )}
          {tab === 'providers' && (
            <>
              <div className="card">
                <div className="card-h">
                  <h3>Default model</h3>
                  <span className="cs">· used for new runs</span>
                </div>
                <div className="card-b">
                  <div className="grid2">
                    <div className="field">
                      <span className="label">Provider</span>
                      <Combobox
                        block
                        label="Provider"
                        items={providers}
                        current={provider}
                        getKey={(p) => p.id}
                        getLabel={(p) => p.label}
                        onSelect={(p) => setLLM({ provider: p.id, model: p.models[0] ?? draft.llm.model })}
                        placeholder="Search providers…"
                        trigger={<SelectTrigger>{provider?.label ?? draft.llm.provider}</SelectTrigger>}
                      />
                    </div>
                    <div className="field">
                      <span className="label">Model</span>
                      {models.length > 0 ? (
                        <Combobox
                          block
                          label="Model"
                          items={models}
                          current={draft.llm.model}
                          getKey={(m) => m}
                          getLabel={(m) => m}
                          getMeta={(m) => modelMetaText(factsOf(draft.llm.provider, m))}
                          minWidth={320}
                          custom={{
                            items: (text) => {
                              const id = customModelId(text);
                              return id && !models.includes(id) ? [id] : [];
                            },
                            note: () => NOT_IN_CATALOG,
                          }}
                          onSelect={(m) => setLLM({ model: m })}
                          placeholder="Search models…"
                          trigger={<SelectTrigger>{draft.llm.model || 'select model'}</SelectTrigger>}
                        />
                      ) : (
                        <input className="input mono" value={draft.llm.model} onChange={(e) => setLLM({ model: e.target.value.trim() })} />
                      )}
                      <ModelFactsLine provider={draft.llm.provider} model={draft.llm.model} className="mt-1 block" />
                    </div>
                  </div>
                  <div className="field" style={{ margin: 0 }}>
                    <span className="label">Reasoning effort</span>
                    <div className="seg" style={{ width: 'fit-content' }}>
                      {(['low', 'medium', 'high', 'xhigh'] as const).map((v) => (
                        <button type="button" key={v} className={draft.llm.reasoningEffort === v ? 'on' : ''} aria-pressed={draft.llm.reasoningEffort === v} onClick={() => setLLM({ reasoningEffort: v })}>
                          {v === 'xhigh' ? 'xHigh' : v[0]!.toUpperCase() + v.slice(1)}
                        </button>
                      ))}
                    </div>
                  </div>
                  <button type="button" className="btn pri" style={{ marginTop: 14 }} disabled={save.isPending} aria-busy={save.isPending} onClick={onSave}>
                    Save
                  </button>
                </div>
              </div>
              <HelperModels
                helpers={draft.llm.helpers}
                onChange={(helpers) => setLLM({ helpers })}
                saving={save.isPending}
                onSave={onSave}
              />
              <EmbeddingModel
                choice={draft.llm.embedding}
                onChange={(embedding) => setLLM({ embedding })}
                saving={save.isPending}
                onSave={onSave}
              />
              <ReadAloudCard />
              <div className="card" style={{ marginTop: 16 }}>
                <div className="card-h">
                  <h3>Model providers</h3>
                  <span className="cs">· keys encrypted at rest</span>
                </div>
                <div className="card-b">
                  {providers.map((p) => {
                    const status = keyByProvider.get(p.id);
                    const has = !!status?.hasKey;
                    const unreadable = !!status?.unreadable;
                    return (
                      <div className="prow" key={p.id}>
                        <span className="plogo">{p.label[0]}</span>
                        <div className="min-w-0 flex-1">
                          <div className="pn">{p.label}</div>
                          <div className="pm">
                            {p.models.length
                              ? p.models
                                  .slice(0, 3)
                                  .map((m) => `${m} (${modelMetaText(factsOf(p.id, m))})`)
                                  .join(', ')
                              : 'no key needed'}
                          </div>
                        </div>
                        {has ? (
                          <span className="badge ok">
                            <span className="hd ok" />
                            Key set
                          </span>
                        ) : unreadable ? (
                          <span
                            className="badge bad"
                            data-tip="The saved key can no longer be read. Enter it again."
                          >
                            <span className="hd bad" />
                            Key unreadable
                          </span>
                        ) : p.needsKey ? (
                          <span className="badge off">
                            <span className="hd un" />
                            No key
                          </span>
                        ) : (
                          <span className="badge off">Keyless</span>
                        )}
                        {(p.needsKey || unreadable) && (
                          <button type="button"
                            className="btn sm"
                            disabled={!keys}
                            onClick={() => {
                              setKeyFor(p);
                              setKeyInput('');
                            }}
                          >
                            {has || unreadable ? 'Replace' : 'Add key'}
                          </button>
                        )}
                        {(has || unreadable) && (
                          <button type="button"
                            className="btn sm danger"
                            disabled={removeKey.isPending}
                            onClick={() =>
                              confirm({
                                title: 'Remove API key',
                                body: `Remove the saved key for ${p.label}? To use its models again you have to enter the key again.`,
                                action: 'Remove',
                                run: () =>
                                  void removeKey
                                    .mutateAsync(p.id)
                                    .then(() => toast(`Key removed for ${p.label}`, 'success'))
                                    .catch(() => toast(`Could not remove the key for ${p.label}`, 'error')),
                              })
                            }
                          >
                            Remove
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </>
          )}

          {tab === 'execution' && (
            <div className="card">
              <div className="card-h">
                <h3>Execution</h3>
              </div>
              <div className="card-b">
                <label className="field">
                  <span className="label">Kali image</span>
                  <input className="input mono" value={draft.execution.dockerImage} onChange={(e) => setExec({ dockerImage: e.target.value })} />
                </label>
                <label className="field">
                  <span className="label">
                    Mobile image <span className="opt">(used by mobile sessions)</span>
                  </span>
                  <input className="input mono" value={draft.execution.mobileDockerImage} onChange={(e) => setExec({ mobileDockerImage: e.target.value })} />
                </label>
                <div className="formrow">
                  <div>
                    <div className="ft">Learn from runs</div>
                    <div className="fd">
                      When a run finishes, save what worked and what did not to the knowledge base for later runs. Uses
                      one extra model call per run. Hosts, names and secrets are left out.
                    </div>
                  </div>
                  <Switch
                    checked={draft.execution.learnFromRuns}
                    onChange={(learnFromRuns) => setExec({ learnFromRuns })}
                    label="Learn from runs"
                  />
                </div>
                <ContextLimits value={draft.execution} onChange={setExec} />
                <button type="button" className="btn pri" style={{ marginTop: 14 }} disabled={save.isPending} aria-busy={save.isPending} onClick={onSave}>
                  Save
                </button>
                <CapabilitiesList />
              </div>
            </div>
          )}

          {tab === 'scope' && (
            <div className="card">
              <div className="card-h">
                <h3>Scope guardrails</h3>
                <span className="cs">· enforced before every command</span>
              </div>
              <div className="card-b">
                <div className="formrow">
                  <div>
                    <div className="ft">Allow private / loopback targets</div>
                    <div className="fd">Permit tool commands against RFC1918 and loopback hosts.</div>
                  </div>
                  <button type="button"
                    className={`toggle${draft.scope.allowPrivateTargets ? ' on' : ''}`}
                    role="switch"
                    aria-checked={draft.scope.allowPrivateTargets}
                    aria-label="Allow private / loopback targets"
                    onClick={() => setScope({ allowPrivateTargets: !draft.scope.allowPrivateTargets })}
                  >
                    <i />
                  </button>
                </div>
                <label className="field" style={{ marginTop: 14 }}>
                  <span className="label">Max requests per second</span>
                  <input
                    className="input"
                    type="number"
                    style={{ width: 140 }}
                    value={String(draft.scope.requestsPerSecond)}
                    onChange={(e) => setScope({ requestsPerSecond: Number(e.target.value) || 0 })}
                  />
                </label>
                <button type="button" className="btn pri" disabled={save.isPending} aria-busy={save.isPending} onClick={onSave}>
                  Save
                </button>
              </div>
            </div>
          )}

          {tab === 'branding' && (
            <div className="card">
              <div className="card-h">
                <h3>Report branding</h3>
              </div>
              <div className="card-b">
                <div className="grid2">
                  <label className="field">
                    <span className="label">Company / team name</span>
                    <input className="input" value={draft.report.companyName} placeholder="REDCELL" onChange={(e) => setReport({ companyName: e.target.value })} />
                  </label>
                  <label className="field">
                    <span className="label">Classification</span>
                    <input className="input" value={draft.report.classification} placeholder="CONFIDENTIAL" onChange={(e) => setReport({ classification: e.target.value })} />
                  </label>
                </div>
                <label className="field">
                  <span className="label">
                    Prepared by / contact <span className="opt">(shown on the cover)</span>
                  </span>
                  <input
                    className="input"
                    value={draft.report.contact ?? ''}
                    placeholder="Security Team, security@company.com"
                    onChange={(e) => setReport({ contact: e.target.value })}
                  />
                </label>
                <button type="button" className="btn pri" disabled={save.isPending} aria-busy={save.isPending} onClick={onSave}>
                  Save branding
                </button>
              </div>
            </div>
          )}

          {tab === 'notifications' && (
            <div className="card">
              <div className="card-h">
                <h3>Notifications</h3>
                <span className="cs">· choose what shows in the bell</span>
              </div>
              <div className="card-b">
                {NOTIF_CATEGORIES.map((c) => (
                  <div className="formrow" key={c.key}>
                    <div>
                      <div className="ft">{c.label}</div>
                      <div className="fd">{c.desc}</div>
                    </div>
                    <button
                      type="button"
                      className={`toggle${draft.notifications[c.key] ? ' on' : ''}`}
                      role="switch"
                      aria-checked={draft.notifications[c.key]}
                      aria-label={c.label}
                      onClick={() => setNotif({ [c.key]: !draft.notifications[c.key] })}
                    >
                      <i />
                    </button>
                  </div>
                ))}
                <div className="formrow">
                  <div>
                    <div className="ft">Open panels when the agent starts using them</div>
                    <div className="fd">
                      Brings up the browser, terminals, device, findings or plan panel the first time a run uses it.
                      Saved in this browser.
                    </div>
                  </div>
                  <Switch
                    checked={autoOpenPanels}
                    onChange={setAutoOpenPanels}
                    label="Open panels when the agent starts using them"
                  />
                </div>
                <div className="formrow">
                  <div>
                    <div className="ft">Browser notifications</div>
                    <div className="fd">
                      {notifPerm === 'granted'
                        ? 'On. You get an alert when a run waits for your answer and this tab is in the background.'
                        : notifPerm === 'denied'
                          ? 'Blocked by this browser. Allow notifications for this site in the browser settings.'
                          : notifPerm === 'unsupported'
                            ? 'Not supported in this browser.'
                            : 'Off. Turn them on to get an alert when a run waits for your answer and this tab is in the background.'}
                    </div>
                  </div>
                  {notifPerm === 'default' ? (
                    <button
                      type="button"
                      className="btn phone:min-h-[var(--rc-tap-min)]!"
                      onClick={() => {
                        void requestNotifyPermission().then((next) => setNotifPerm(next));
                      }}
                    >
                      Enable browser notifications
                    </button>
                  ) : (
                    <span className="cs">
                      {notifPerm === 'granted'
                        ? 'Enabled'
                        : notifPerm === 'denied'
                          ? 'Blocked'
                          : 'Not supported'}
                    </span>
                  )}
                </div>
                <button type="button" className="btn pri" disabled={save.isPending} aria-busy={save.isPending} onClick={onSave}>
                  Save notifications
                </button>
              </div>
            </div>
          )}

          {tab === 'integrations' && (
            <div className="card">
              <div className="card-h">
                <h3>ngrok</h3>
                <span className="cs">· catch reverse shells without opening a port</span>
              </div>
              <div className="card-b">
                <p className="fd" style={{ marginBottom: 14 }}>
                  With an ngrok auth token, REDCELL opens a TCP tunnel on demand so a target can call
                  back through ngrok. Works on a free ngrok account and needs no inbound ports on the
                  server.
                </p>
                <div className="prow">
                  <span className="plogo">n</span>
                  <div style={{ flex: 1 }}>
                    <div className="pn">Auth token</div>
                    <div className="pm">Encrypted at rest. Find it in your ngrok dashboard.</div>
                  </div>
                  {ngrok?.configured ? (
                    <span className="badge ok">
                      <span className="hd ok" />
                      Configured
                    </span>
                  ) : (
                    <span className="badge off">
                      <span className="hd un" />
                      Not set
                    </span>
                  )}
                  {ngrok?.configured && (
                    <button type="button" className="btn sm danger" disabled={clearNgrok.isPending} onClick={askRemoveNgrok}>
                      Remove
                    </button>
                  )}
                </div>
                <div className="field" style={{ marginTop: 14 }}>
                  <span className="label">{ngrok?.configured ? 'Replace token' : 'Auth token'}</span>
                  <input
                    className="input mono"
                    type="password"
                    value={ngrokInput}
                    placeholder="2a…"
                    onChange={(e) => setNgrokInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && ngrokInput.trim() && void saveNgrok()}
                  />
                </div>
                <button type="button" className="btn pri" disabled={!ngrokInput.trim() || setNgrok.isPending} onClick={() => void saveNgrok()}>
                  Save token
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {confirmDialog}
      <Dialog
        open={!!keyFor}
        onClose={() => setKeyFor(null)}
        title={keyFor ? `${keyFor.label} API key` : 'API key'}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setKeyFor(null)}>
              Cancel
            </button>
            <button type="button" className="btn pri" disabled={!keyInput.trim() || setKey.isPending || !keys} onClick={saveKey}>
              Save key
            </button>
          </>
        }
      >
        <label className="field" style={{ margin: 0 }}>
          <span className="label">API key</span>
          <input
            className="input mono"
            type="password"
            autoFocus
            value={keyInput}
            placeholder="sk-…"
            onChange={(e) => setKeyInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && keyInput.trim() && void saveKey()}
          />
        </label>
      </Dialog>
    </div>
  );
}

const FEATURE_LABELS: Record<string, string> = {
  live_execution: 'Live execution',
  reverse_shell_catch: 'Catch reverse shells',
  network_pivot: 'Network pivoting',
  dynamic_mobile: 'Dynamic mobile (Android)',
  self_update: 'Update from the console',
};

function CapabilitiesList() {
  const { data } = useCapabilities();
  if (!data) return null;
  const { host, features } = data;
  const meta = [host.os, host.arch, host.cpus ? `${host.cpus} vCPU` : '', host.ramGb ? `${host.ramGb} GB` : '']
    .filter(Boolean)
    .join(' · ');
  return (
    <div style={{ marginTop: 18, borderTop: '1px solid var(--line-soft)', paddingTop: 14 }}>
      <div className="ft" style={{ marginBottom: 2 }}>This deployment can</div>
      <div className="fd" style={{ marginBottom: 10 }}>{meta || 'host capabilities'}</div>
      {Object.entries(features).map(([key, f]) => (
        <div className="formrow" key={key}>
          <div>
            <div className="ft">{FEATURE_LABELS[key] ?? key}</div>
            <div className="fd">{f.reason}</div>
          </div>
          <span className={`badge ${f.available ? 'ok' : 'off'}`}>
            <span className={`hd ${f.available ? 'ok' : 'un'}`} />
            {f.available ? 'Available' : 'Unavailable'}
          </span>
        </div>
      ))}
    </div>
  );
}
