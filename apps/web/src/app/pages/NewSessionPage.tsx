import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  useAvailableModels,
  useCapabilities,
  useCreateSession,
  useProxies,
  useServers,
  useVpnProfiles,
} from '@/features/hooks';
import { useApi } from '@/lib/api';
import { Markdown } from '@/components/ui/Markdown';
import { MessageComposer } from '@/components/ui/MessageComposer';
import { Thinking } from '@/components/ui/Thinking';
import { Select } from '@/components/ui/Dropdown';
import { toast } from '@/components/ui/toast';
import type { InterceptionMode, NoiseProfile, Server, SessionKind } from '@redcell/api-client';
import { Icon } from '@/components/ui/Icon';
import { errorDetail } from '@/lib/errors';

type Msg = { id: string; role: 'operator' | 'assistant'; text: string };
type Draft = {
  kind: SessionKind;
  name: string;
  client: string;
  targets: string;
  scope: string;
  roe: string;
  brief: string;
  source: string;
  serverId: string;
  proxyId: string;
  vpnProfileId: string;
  provider: string;
  model: string;
  noiseProfile: NoiseProfile;
  interceptionMode: InterceptionMode;
  extraServers: { serverId: string; role: 'mobile' | 'pivot' }[];
};

const apiBase = (import.meta.env.VITE_API_BASE_URL ?? '/api/v1') as string;
const lines = (s: string) => [...new Set(s.split('\n').map((x) => x.trim()).filter(Boolean))];
let seq = 0;
const mkMsg = (role: Msg['role'], text: string): Msg => ({ id: `m${++seq}`, role, text });

export function NewSessionPage() {
  const nav = useNavigate();
  const api = useApi();
  const create = useCreateSession();
  const { data: servers } = useServers();
  const { data: proxies } = useProxies();
  const { data: vpnProfiles } = useVpnProfiles();
  const { data: models } = useAvailableModels();

  const [draft, setDraft] = useState<Draft>({
    kind: 'network',
    name: '',
    client: '',
    targets: '',
    scope: '',
    roe: '',
    brief: '',
    source: '',
    serverId: '',
    proxyId: '',
    vpnProfileId: '',
    provider: '',
    model: '',
    noiseProfile: 'balanced',
    interceptionMode: 'autonomous',
    extraServers: [],
  });
  const [files, setFiles] = useState<File[]>([]);
  const [messages, setMessages] = useState<Msg[]>([
    mkMsg(
      'assistant',
      "Tell me what you're working on and I'll help scope it. You can target a URL, domain, IP range, or CTF machine for pentesting, provide a repo for code review, describe a bug bounty program, set up threat intel gathering, or anything else security-related. I'll draft the session on the right as we go.",
    ),
  ]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const objectiveTemplates = [
    { label: 'Pentest web app', value: 'Penetration test a web application at ' },
    { label: 'Solve CTF challenge', value: 'Solve a CTF challenge. The target machine is at ' },
    { label: 'Research vulnerability', value: 'Research and analyze a vulnerability in ' },
    { label: 'Bug bounty', value: 'Bug bounty hunting on the program at ' },
    { label: 'OSINT investigation', value: 'Conduct an OSINT investigation on ' },
  ];

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, [messages.length, busy]);

  const modelOptions = useMemo(
    () => [
      { id: '', label: 'Default (from Settings)' },
      ...(models ?? []).map((m) => ({ id: `${m.provider}::${m.model}`, label: `${m.model} · ${m.providerLabel}` })),
    ],
    [models],
  );

  const patch = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }));
  const isCode = draft.kind === 'code';
  const isMobile = draft.kind === 'mobile';
  const isNetwork = draft.kind === 'network';
  const canCreate =
    draft.name.trim().length > 0 &&
    (isCode
      ? draft.source.trim().length > 0
      : isMobile
        ? files.length > 0
        : isNetwork
          ? lines(draft.targets).length > 0 || lines(draft.scope).length > 0
          : true);

  const send = async () => {
    const text = input.trim();
    if (!text || busy) return;
    setInput('');
    const history = [...messages, mkMsg('operator', text)];
    setMessages(history);
    setBusy(true);
    try {
      const res = await api.ai.draftChat({
        messages: history.map((m) => ({ role: m.role === 'operator' ? 'user' : 'assistant', content: m.text })),
      });
      setMessages((m) => [...m, mkMsg('assistant', res.reply)]);
      const p = res.proposal;
      if (p) {
        setDraft((d) => ({
          ...d,
          kind: p.kind ?? d.kind,
          name: p.name ?? d.name,
          client: p.client ?? d.client,
          source: p.source ?? d.source,
          scope: p.scope && p.scope.length ? p.scope.join('\n') : d.scope,
          targets: p.targets && p.targets.length ? p.targets.join('\n') : d.targets,
          roe: p.roe ?? d.roe,
          brief: p.brief ?? d.brief,
        }));
      }
    } catch {
      setMessages((m) => [
        ...m,
        mkMsg('assistant', 'Something went wrong reaching the model. Check the provider key in Settings and try again.'),
      ]);
    } finally {
      setBusy(false);
    }
  };

  const onCreate = async () => {
    if (!canCreate) return;
    let created;
    try {
      created = await create.mutateAsync({
      name: draft.name.trim(),
      client: draft.client.trim() || 'Unknown',
      kind: draft.kind,
      source: isCode ? draft.source.trim() : undefined,
      targets: isCode || isMobile ? [] : lines(draft.targets),
      scope: isCode || isMobile ? [] : lines(draft.scope),
      roe: draft.roe.trim() || undefined,
      brief: draft.brief.trim() || undefined,
      serverId: draft.serverId || undefined,
      proxyId: draft.proxyId || undefined,
      vpnProfileId: !isMobile && draft.vpnProfileId ? draft.vpnProfileId : undefined,
      provider: draft.provider || undefined,
      model: draft.model || undefined,
      noiseProfile: draft.noiseProfile,
      interceptionMode: draft.interceptionMode,
      servers: draft.extraServers.length ? draft.extraServers : undefined,
      });
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not create the session', 'error');
      return;
    }
    for (const f of files) {
      const fd = new FormData();
      fd.append('file', f);
      fd.append('kind', 'assessment');
      try {
        const res = await fetch(`${apiBase}/sessions/${created.id}/files`, { method: 'POST', body: fd, credentials: 'include' });
        if (!res.ok) throw new Error(String(res.status));
      } catch {
        toast(`Could not upload ${f.name}`, 'error');
      }
    }
    toast('Session created', 'success');
    nav(`/sessions/${created.id}`);
  };

  return (
    <div className="wrap">
      <div className="split">
        <div className="card chatcard">
          <div className="card-h" style={{ padding: '13px 16px 12px', borderBottom: '1px solid var(--line-soft)' }}>
            <h3>Plan the engagement</h3>
            <span className="cs">· AI planner</span>
          </div>
          <div className="cscroll" ref={scroller}>
            {messages.map((m) => (
              <div key={m.id} className={`msg ${m.role === 'operator' ? 'op' : 'as'} msg-in`}>
                <div className="who">{m.role === 'operator' ? 'you' : 'planner'}</div>
                <div className="bub">{m.role === 'operator' ? m.text : <Markdown>{m.text}</Markdown>}</div>
              </div>
            ))}
            {busy ? <Thinking /> : null}
          </div>
          {messages.length <= 1 && !busy ? (
            <div className="flex flex-wrap gap-1.5 px-4 pb-2">
              {objectiveTemplates.map((t) => (
                <button
                  type="button"
                  key={t.label}
                  className="rounded-[var(--radius)] border border-border2 bg-panel px-2.5 py-1 text-[11px] font-medium text-muted transition-colors hover:bg-elev hover:text-text"
                  onClick={() => setInput(t.value)}
                >
                  {t.label}
                </button>
              ))}
            </div>
          ) : null}
          <div className="px-4 pb-4 pt-1">
            <MessageComposer
              value={input}
              onChange={setInput}
              onSubmit={() => void send()}
              placeholder="Describe the target..."
              sendDisabled={!input.trim() || busy}
              textareaRef={inputRef}
            />
          </div>
        </div>

        <div className="card">
          <div className="card-b">
            <label className="field">
              <span className="label">Name</span>
              <input className="input" value={draft.name} placeholder="ACME External Q3" onChange={(e) => patch({ name: e.target.value })} />
            </label>
            <div className="grid2">
              <label className="field">
                <span className="label">Client</span>
                <input className="input" value={draft.client} placeholder="ACME Corp" onChange={(e) => patch({ client: e.target.value })} />
              </label>
              <div className="field">
                <span className="label">Type</span>
                <div className="seg">
                  <button type="button" className={draft.kind === 'general' ? 'on' : ''} onClick={() => patch({ kind: 'general' })}>
                    General
                  </button>
                  <button type="button" className={draft.kind === 'network' ? 'on' : ''} onClick={() => patch({ kind: 'network' })}>
                    Network
                  </button>
                  <button type="button" className={draft.kind === 'osint' ? 'on' : ''} onClick={() => patch({ kind: 'osint' })}>
                    OSINT
                  </button>
                  <button type="button" className={draft.kind === 'code' ? 'on' : ''} onClick={() => patch({ kind: 'code' })}>
                    Code
                  </button>
                  <button type="button" className={draft.kind === 'mobile' ? 'on' : ''} onClick={() => patch({ kind: 'mobile', vpnProfileId: '' })}>
                    Mobile
                  </button>
                </div>
              </div>
            </div>

            {isCode ? (
              <label className="field">
                <span className="label">
                  Source <span className="opt">(git URL or local folder)</span>
                </span>
                <input className="input mono" value={draft.source} placeholder="https://github.com/org/repo" onChange={(e) => patch({ source: e.target.value })} />
              </label>
            ) : isMobile ? (
              <div className="field">
                <span className="label">App binary</span>
                <div className="fd">Upload the APK, AAB, or IPA below. It is staged in the container and reviewed statically.</div>
              </div>
            ) : (
              <>
                <label className="field">
                  <span className="label">
                    Scope <span className="opt">(domains, wildcards, CIDRs)</span>
                  </span>
                  <textarea className="textarea mono" value={draft.scope} placeholder={'*.example.com\n10.0.0.0/24'} onChange={(e) => patch({ scope: e.target.value })} />
                </label>
                <label className="field">
                  <span className="label">
                    Targets <span className="opt">(concrete URLs / IPs)</span>
                  </span>
                  <textarea className="textarea mono" value={draft.targets} placeholder={'https://app.example.com'} onChange={(e) => patch({ targets: e.target.value })} />
                </label>
              </>
            )}

            <div className="field">
              <span className="label">Execution server</span>
              <Select
                value={draft.serverId}
                onChange={(v) => patch({ serverId: v })}
                options={[
                  { value: '', label: 'Local (this host)' },
                  ...(servers ?? []).map((s) => ({ value: s.id, label: s.name })),
                ]}
              />
            </div>
            <div className="grid2">
              <div className="field">
                <span className="label">
                  Egress proxy <span className="opt">(optional)</span>
                </span>
                <Select
                  value={draft.proxyId}
                  disabled={!!draft.vpnProfileId}
                  onChange={(v) => patch({ proxyId: v, vpnProfileId: v ? '' : draft.vpnProfileId })}
                  options={[
                    { value: '', label: 'Direct (no proxy)' },
                    ...(proxies ?? []).map((p) => ({ value: p.id, label: p.label })),
                  ]}
                />
              </div>
              <div className="field">
                <span className="label">
                  VPN <span className="opt">(optional)</span>
                </span>
                <Select
                  value={draft.vpnProfileId}
                  disabled={!!draft.proxyId || isMobile}
                  onChange={(v) => patch({ vpnProfileId: v, proxyId: v ? '' : draft.proxyId })}
                  options={[
                    { value: '', label: 'No VPN' },
                    ...(vpnProfiles ?? []).map((v) => ({ value: v.id, label: v.name })),
                  ]}
                />
              </div>
            </div>
            <EgressNote
              proxyId={draft.proxyId}
              vpnProfileId={draft.vpnProfileId}
              mobile={isMobile}
              server={(servers ?? []).find((s) => s.id === draft.serverId)}
              local={!draft.serverId}
            />

            <div className="field">
              <span className="label">
                Additional hosts <span className="opt">(mobile device / pivot, optional)</span>
              </span>
              {isMobile ? <MobileDeviceHint /> : null}
              {draft.extraServers.map((es, i) => (
                <div key={`${es.serverId}-${i}`} className="mt-1.5 flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate font-mono text-xs text-muted">
                    {(servers ?? []).find((x) => x.id === es.serverId)?.name ?? es.serverId}
                  </span>
                  <div className="w-36 flex-none">
                    <Select
                      value={es.role}
                      onChange={(role) =>
                        patch({
                          extraServers: draft.extraServers.map((x, j) => (j === i ? { ...x, role } : x)),
                        })
                      }
                      options={[
                        { value: 'pivot', label: 'Pivot' },
                        { value: 'mobile', label: 'Mobile device' },
                      ]}
                    />
                  </div>
                  <button
                    type="button"
                    className="tiletb-btn"
                    data-tip="Remove host"
                    onClick={() => patch({ extraServers: draft.extraServers.filter((_, j) => j !== i) })}
                  >
                    <Icon name="close" size={12} />
                  </button>
                </div>
              ))}
              <div className="mt-1.5">
                <Select
                  value=""
                  placeholder="Add a host…"
                  onChange={(id) => {
                    if (id) patch({ extraServers: [...draft.extraServers, { serverId: id, role: 'pivot' }] });
                  }}
                  options={(servers ?? [])
                    .filter((s) => s.id !== draft.serverId && !draft.extraServers.some((es) => es.serverId === s.id))
                    .map((s) => ({ value: s.id, label: s.name }))}
                />
              </div>
            </div>

            <label className="field">
              <span className="label">Model</span>
              <Select
                value={draft.model ? `${draft.provider}::${draft.model}` : ''}
                onChange={(id) => {
                  if (!id) return patch({ provider: '', model: '' });
                  const [provider, model] = id.split('::');
                  patch({ provider: provider ?? '', model: model ?? '' });
                }}
                options={modelOptions.map((o) => ({ value: o.id, label: o.label }))}
              />
            </label>

            <div className="field">
              <span className="label">Noise profile</span>
              <div className="seg">
                <button type="button" className={draft.noiseProfile === 'quiet' ? 'on' : ''} onClick={() => patch({ noiseProfile: 'quiet' })}>
                  Quiet
                </button>
                <button type="button" className={draft.noiseProfile === 'balanced' ? 'on' : ''} onClick={() => patch({ noiseProfile: 'balanced' })}>
                  Balanced
                </button>
                <button type="button" className={draft.noiseProfile === 'aggressive' ? 'on' : ''} onClick={() => patch({ noiseProfile: 'aggressive' })}>
                  Aggressive
                </button>
              </div>
              <p className="mt-1 text-[11px] text-faint">
                {draft.noiseProfile === 'quiet'
                  ? 'Slow, stealthy pacing. Best for avoiding detection on monitored targets.'
                  : draft.noiseProfile === 'aggressive'
                    ? 'Fast, high-throughput scanning. Only for lab/CTF environments.'
                    : 'Moderate pacing with burst allowance. Suitable for most engagements.'}
              </p>
            </div>

            <div className="field">
              <span className="label">Interception mode</span>
              <div className="seg">
                <button type="button" className={draft.interceptionMode === 'autonomous' ? 'on' : ''} onClick={() => patch({ interceptionMode: 'autonomous' })}>
                  Autonomous
                </button>
                <button type="button" className={draft.interceptionMode === 'supervised' ? 'on' : ''} onClick={() => patch({ interceptionMode: 'supervised' })}>
                  Supervised
                </button>
                <button type="button" className={draft.interceptionMode === 'rules' ? 'on' : ''} onClick={() => patch({ interceptionMode: 'rules' })}>
                  Rules
                </button>
              </div>
            </div>

            <label className="field">
              <span className="label">Rules of engagement</span>
              <textarea className="textarea" value={draft.roe} rows={2} placeholder="Testing window, no-DoS, exclusions…" onChange={(e) => patch({ roe: e.target.value })} />
            </label>
            <label className="field">
              <span className="label">
                Engagement brief <span className="opt">(handed to the agents)</span>
              </span>
              <textarea className="textarea" value={draft.brief} rows={4} placeholder="What to focus on, what to skip, the objective…" onChange={(e) => patch({ brief: e.target.value })} />
            </label>

            <div className="field">
              <span className="label">
                Assessment files <span className="opt">(staged at /root/assessment)</span>
              </span>
              <div style={{ display: 'grid', gap: 6 }}>
                {files.map((f, i) => (
                  <div key={`${f.name}-${i}`} className="formrow" style={{ padding: '8px 0' }}>
                    <span className="mono meta">{f.name}</span>
                    <button type="button" className="btn sm ghost" onClick={() => setFiles((xs) => xs.filter((_, j) => j !== i))}>
                      Remove
                    </button>
                  </div>
                ))}
                <label className="btn ghost" style={{ borderStyle: 'dashed', borderColor: 'var(--line)', justifyContent: 'center', cursor: 'pointer' }}>
                  <Icon name="plus" />
                  Add files
                  <input
                    type="file"
                    multiple
                    style={{ display: 'none' }}
                    onChange={(e) => {
                      const picked = Array.from(e.target.files ?? []);
                      if (picked.length) setFiles((xs) => [...xs, ...picked]);
                      e.target.value = '';
                    }}
                  />
                </label>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
              <button type="button" className="btn pri" style={{ flex: 1, justifyContent: 'center' }} disabled={!canCreate || create.isPending} onClick={onCreate}>
                Create session
              </button>
              <button type="button" className="btn" onClick={() => nav('/sessions')}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function EgressNote({
  proxyId,
  vpnProfileId,
  mobile,
  server,
  local,
}: {
  proxyId: string;
  vpnProfileId: string;
  mobile: boolean;
  server?: Server;
  local: boolean;
}) {
  const { data: caps } = useCapabilities();
  const notes: { text: string; warn?: boolean }[] = [];
  if (mobile) notes.push({ text: 'A VPN is not available for mobile sessions.' });
  else if (vpnProfileId) {
    notes.push({ text: "The VPN carries this session's traffic, so the egress proxy is off. Set VPN to No VPN to pick a proxy." });
    const localVpn = caps?.features?.vpn_client;
    if (local && caps?.host?.dockerReachable && localVpn && !localVpn.available) {
      notes.push({ text: `This host cannot run the VPN: ${localVpn.reason}.`, warn: true });
    } else if (server && server.vpnReady === false) {
      notes.push({ text: `${server.name} has no tun device, so the VPN cannot start there.`, warn: true });
    } else if (server && server.vpnReady == null) {
      notes.push({ text: `Test ${server.name} on the Servers page to check that it can run a VPN.` });
    }
  } else if (proxyId) {
    notes.push({ text: 'The egress proxy carries this session\'s traffic, so the VPN is off. Set the proxy to Direct to pick a VPN.' });
  }
  if (!notes.length) return null;
  return (
    <div className="-mt-1 mb-1 grid gap-0.5">
      {notes.map((n) => (
        <p key={n.text} className={`text-[11px] ${n.warn ? 'text-crit' : 'text-faint'}`}>
          {n.text}
        </p>
      ))}
    </div>
  );
}

function MobileDeviceHint() {
  const { data: caps } = useCapabilities();
  const dyn = caps?.features?.dynamic_mobile;
  let text: string;
  if (dyn?.available) {
    text =
      'This deployment can run the app live on its own host, so no device host is required. You can still attach a Linux host below to run the device elsewhere.';
  } else if (dyn) {
    text = `${dyn.reason.charAt(0).toUpperCase()}${dyn.reason.slice(1)}. The mobile review stays static-only until then.`;
  } else {
    text =
      'To run the app live, this deployment must be a Linux host with redroid, or attach a Linux host below as a “Mobile device”. Otherwise the mobile review stays static-only.';
  }
  return <p className="mb-1 text-[11px] text-faint">{text}</p>;
}
