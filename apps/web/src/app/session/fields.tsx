import { useMemo } from 'react';
import type {
  AvailableModel,
  InterceptionMode,
  NoiseProfile,
  Server,
  Session,
  SessionKind,
  SessionSettingsValues,
  SettingsField,
  UpdateSessionInput,
} from '@redcell/api-client';
import { useAvailableModels, useCapabilities, useProxies, useReadyProviders, useServers, useSettings, useVpnProfiles } from '@/features/hooks';
import { ModelFactsLine } from '@/features/ModelFacts';
import { customModels } from '@/lib/customModel';
import { NOT_IN_CATALOG, modelMetaText } from '@/lib/modelMeta';
import { Select } from '@/components/ui/Dropdown';
import { Combobox } from '@/components/ui/Combobox';
import { Icon } from '@/components/ui/Icon';

export const KIND_OPTIONS: { value: SessionKind; label: string }[] = [
  { value: 'general', label: 'General' },
  { value: 'network', label: 'Network' },
  { value: 'osint', label: 'OSINT' },
  { value: 'code', label: 'Code' },
  { value: 'mobile', label: 'Mobile' },
];

export const NOISE_OPTIONS: { value: NoiseProfile; label: string }[] = [
  { value: 'quiet', label: 'Quiet' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'aggressive', label: 'Aggressive' },
];

export const INTERCEPTION_OPTIONS: { value: InterceptionMode; label: string }[] = [
  { value: 'autonomous', label: 'Autonomous' },
  { value: 'supervised', label: 'Supervised' },
  { value: 'rules', label: 'Rules' },
];

export const FIELD_LABELS: Record<SettingsField, string> = {
  name: 'Name',
  client: 'Client',
  kind: 'Type',
  source: 'Source',
  scope: 'Scope',
  targets: 'Targets',
  exclusions: 'Exclusions',
  serverId: 'Execution server',
  proxyId: 'Egress proxy',
  vpnProfileId: 'VPN',
  servers: 'Additional hosts',
  provider: 'Model',
  model: 'Model',
  noiseProfile: 'Noise profile',
  interceptionMode: 'Interception mode',
  roe: 'Rules of engagement',
  brief: 'Engagement brief',
};

export const APPLY_NOW: SettingsField[] = ['name', 'client', 'exclusions', 'interceptionMode'];

export function noiseHint(n: NoiseProfile): string {
  if (n === 'quiet') return 'Slow, stealthy pacing. Best for avoiding detection on monitored targets.';
  if (n === 'aggressive') return 'Fast, high-throughput scanning. Only for lab or CTF environments.';
  return 'Moderate pacing with burst allowance. Suitable for most engagements.';
}

export function lines(s: string): string[] {
  return [...new Set(s.split('\n').map((x) => x.trim()).filter(Boolean))];
}

export function valuesOf(s: Session): SessionSettingsValues {
  return {
    name: s.name,
    client: s.client ?? '',
    kind: s.kind,
    source: s.source ?? '',
    scope: [...(s.scope ?? [])],
    targets: [...(s.targets ?? [])],
    exclusions: [...(s.exclusions ?? [])],
    serverId: s.serverId ?? '',
    proxyId: s.proxyId ?? '',
    vpnProfileId: s.vpnProfileId ?? '',
    servers: (s.servers ?? [])
      .filter((x) => x.role === 'pivot' || x.role === 'mobile')
      .map((x) => ({ serverId: x.serverId, role: x.role as 'pivot' | 'mobile' })),
    provider: s.provider ?? '',
    model: s.model ?? '',
    noiseProfile: s.noiseProfile,
    interceptionMode: s.interceptionMode,
    roe: s.roe ?? '',
    brief: s.brief ?? '',
  };
}

export function startBlocker(values: SessionSettingsValues, hasAppFile: boolean | null): string | null {
  if (!values.name.trim()) return 'Give the session a name first.';
  if (values.kind === 'network' || values.kind === 'general') {
    if (!values.targets.length) return 'Add at least one target first.';
    if (!values.scope.length) return 'Add at least one scope entry first.';
  } else if (values.kind === 'osint') {
    if (!values.targets.length && !values.scope.length) return 'Add the subject of the investigation as a target first.';
  } else if (values.kind === 'code') {
    if (!values.source.trim()) return 'Add the repository URL or folder first.';
  } else if (values.kind === 'mobile' && hasAppFile === false) {
    return 'Upload the app binary first.';
  }
  return null;
}

export function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function toUpdate(patch: Partial<SessionSettingsValues>): UpdateSessionInput {
  const out: UpdateSessionInput = {};
  for (const [key, value] of Object.entries(patch) as [SettingsField, unknown][]) {
    if (key === 'serverId' || key === 'proxyId' || key === 'vpnProfileId') {
      out[key] = (value as string) || null;
    } else if (key === 'provider' || key === 'model') {
      out.provider = (patch.provider ?? '') as string;
      out.model = (patch.model ?? '') as string;
    } else {
      (out as Record<string, unknown>)[key] = value;
    }
  }
  return out;
}

export function changedPatch(
  before: SessionSettingsValues,
  after: SessionSettingsValues,
): Partial<SessionSettingsValues> {
  const out: Partial<SessionSettingsValues> = {};
  for (const key of Object.keys(after) as SettingsField[]) {
    if (!same(before[key], after[key])) (out as Record<string, unknown>)[key] = after[key];
  }
  if ('provider' in out || 'model' in out) {
    out.provider = after.provider;
    out.model = after.model;
  }
  return out;
}

export function useSettingsLookups() {
  const { data: servers } = useServers();
  const { data: proxies } = useProxies();
  const { data: vpnProfiles } = useVpnProfiles();
  const { data: models } = useAvailableModels();
  const ready = useReadyProviders();
  return useMemo(() => {
    const serverList = servers ?? [];
    return {
      models: models ?? [],
      ready: ready ?? [],
      servers: serverList,
      serverOptions: [
        { value: '', label: 'Local (this host)' },
        ...serverList.map((s) => ({ value: s.id, label: s.name })),
      ],
      proxyOptions: [
        { value: '', label: 'Direct (no proxy)' },
        ...(proxies ?? []).map((p) => ({ value: p.id, label: p.label })),
      ],
      vpnOptions: [{ value: '', label: 'No VPN' }, ...(vpnProfiles ?? []).map((v) => ({ value: v.id, label: v.name }))],
      serverName: (id: string) => (id ? (serverList.find((s) => s.id === id)?.name ?? id) : 'Local (this host)'),
      proxyName: (id: string) => (id ? ((proxies ?? []).find((p) => p.id === id)?.label ?? id) : 'Direct'),
      vpnName: (id: string) => (id ? ((vpnProfiles ?? []).find((v) => v.id === id)?.name ?? id) : 'No VPN'),
      server: (id: string): Server | undefined => serverList.find((s) => s.id === id),
    };
  }, [servers, proxies, vpnProfiles, models, ready]);
}

export type SettingsLookups = ReturnType<typeof useSettingsLookups>;

export function kindLabel(kind: SessionKind): string {
  return KIND_OPTIONS.find((k) => k.value === kind)?.label ?? kind;
}

export function egressText(v: SessionSettingsValues, l: SettingsLookups): string {
  if (v.vpnProfileId) return `VPN ${l.vpnName(v.vpnProfileId)}`;
  if (v.proxyId) return `Proxy ${l.proxyName(v.proxyId)}`;
  return 'Direct';
}

export function modelText(v: SessionSettingsValues): string {
  return v.model ? v.model : 'Default model';
}

export function summaryLine(v: SessionSettingsValues, l: SettingsLookups): string {
  const parts = [v.name || 'Untitled', kindLabel(v.kind)];
  if (v.kind === 'code') parts.push(v.source || 'no source');
  else if (v.targets.length) parts.push(v.targets.length === 1 ? v.targets[0]! : `${v.targets.length} targets`);
  parts.push(egressText(v, l));
  return parts.join(', ');
}

export function Seg<T extends string>({
  value,
  options,
  onChange,
  label,
  disabled,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <div className="seg flex-wrap" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          disabled={disabled}
          aria-pressed={value === o.value}
          className={value === o.value ? 'on' : ''}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

const DEFAULT_MODEL: AvailableModel = { provider: '', providerLabel: 'From Settings', model: '' };

export function ModelSelect({
  provider,
  model,
  onChange,
  lookups,
}: {
  provider: string;
  model: string;
  onChange: (provider: string, model: string) => void;
  lookups: SettingsLookups;
}) {
  const { data: settings } = useSettings();
  const items = [DEFAULT_MODEL, ...lookups.models];
  const current = model
    ? (lookups.models.find((m) => m.model === model && (!provider || m.provider === provider)) ?? {
        provider,
        providerLabel: lookups.ready.find((p) => p.id === provider)?.label ?? provider,
        model,
      })
    : DEFAULT_MODEL;
  const shown = model
    ? { provider: provider || current.provider, model }
    : { provider: settings?.llm.provider ?? '', model: settings?.llm.model ?? '' };
  return (
    <div className="flex flex-col gap-1">
      <Combobox
        block
        items={items}
        current={current}
        getKey={(m) => `${m.provider}:${m.model}`}
        getLabel={(m) => (m.model ? m.model : 'Default (from Settings)')}
        getSublabel={(m) => (m.model ? m.providerLabel : settings?.llm.model ? `${m.providerLabel}: ${settings.llm.model}` : m.providerLabel)}
        getMeta={(m) => (m.model ? modelMetaText(m) : '')}
        minWidth={320}
        placeholder="Search models…"
        custom={{
          items: (text) => customModels(text, lookups.models, lookups.ready, shown.provider),
          note: () => NOT_IN_CATALOG,
        }}
        onSelect={(m) => onChange(m.provider, m.model)}
        trigger={
          <span className="selectn flex items-center text-left">
            <span className="min-w-0 flex-1 truncate">{model ? model : 'Default (from Settings)'}</span>
          </span>
        }
      />
      <ModelFactsLine provider={shown.provider} model={shown.model} />
    </div>
  );
}

export function EgressNote({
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
    notes.push({ text: 'This session uses the egress proxy, so the VPN is off. Set the proxy to Direct to pick a VPN.' });
  }
  if (proxyId && !vpnProfileId) {
    notes.push({
      text: 'The proxy is set through environment variables, so tools that read them go through it. Raw tools such as nmap, netcat, hydra and ssh ignore those variables and connect straight from the machine the session runs on.',
      warn: true,
    });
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

export function MobileDeviceHint() {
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
      'To run the app live, this deployment must be a Linux host with redroid, or attach a Linux host below as a mobile device. Otherwise the mobile review stays static-only.';
  }
  return <p className="mb-1 text-[11px] text-faint">{text}</p>;
}

export function AdditionalHosts({
  value,
  executionId,
  onChange,
  lookups,
}: {
  value: SessionSettingsValues['servers'];
  executionId: string;
  onChange: (next: SessionSettingsValues['servers']) => void;
  lookups: SettingsLookups;
}) {
  return (
    <div>
      {value.map((es, i) => (
        <div key={`${es.serverId}-${i}`} className="mt-1.5 flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate font-mono text-xs text-muted">{lookups.serverName(es.serverId)}</span>
          <div className="w-36 flex-none">
            <Select
              label={`Role for ${lookups.serverName(es.serverId)}`}
              value={es.role}
              onChange={(role) => onChange(value.map((x, j) => (j === i ? { ...x, role } : x)))}
              options={[
                { value: 'pivot' as const, label: 'Pivot' },
                { value: 'mobile' as const, label: 'Mobile device' },
              ]}
            />
          </div>
          <button
            type="button"
            className="tiletb-btn"
            data-tip="Remove host"
            aria-label={`Remove ${lookups.serverName(es.serverId)}`}
            onClick={() => onChange(value.filter((_, j) => j !== i))}
          >
            <Icon name="close" size={12} />
          </button>
        </div>
      ))}
      <div className="mt-1.5">
        <Select
          label="Additional host"
          value=""
          placeholder="Add a host…"
          onChange={(id) => {
            if (id) onChange([...value, { serverId: id, role: 'pivot' }]);
          }}
          options={lookups.servers
            .filter((s) => s.id !== executionId && !value.some((es) => es.serverId === s.id))
            .map((s) => ({ value: s.id, label: s.name }))}
        />
      </div>
    </div>
  );
}
