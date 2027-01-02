import { useEffect, useState } from 'react';
import type { SessionSettingsValues } from '@redcell/api-client';
import {
  AdditionalHosts,
  EgressNote,
  INTERCEPTION_OPTIONS,
  MobileDeviceHint,
  ModelSelect,
  NOISE_OPTIONS,
  Seg,
  lines,
  noiseHint,
  type SettingsLookups,
} from './fields';
import { KIND_OPTIONS } from '@/lib/sessionKinds';
import { Select } from '@/components/ui/Dropdown';

function ListField({
  label,
  hint,
  value,
  placeholder,
  onChange,
}: {
  label: string;
  hint: string;
  value: string[];
  placeholder: string;
  onChange: (next: string[]) => void;
}) {
  const [text, setText] = useState(value.join('\n'));
  useEffect(() => {
    setText((current) => (lines(current).join('\n') === value.join('\n') ? current : value.join('\n')));
  }, [value]);
  return (
    <label className="field">
      <span className="label">
        {label} <span className="opt">({hint})</span>
      </span>
      <textarea
        className="textarea mono"
        value={text}
        placeholder={placeholder}
        onChange={(e) => {
          setText(e.target.value);
          onChange(lines(e.target.value));
        }}
      />
    </label>
  );
}

export function SessionSettingsForm({
  values,
  onChange,
  lookups,
}: {
  values: SessionSettingsValues;
  onChange: (patch: Partial<SessionSettingsValues>) => void;
  lookups: SettingsLookups;
}) {
  const isCode = values.kind === 'code';
  const isMobile = values.kind === 'mobile';
  return (
    <>
      <label className="field">
        <span className="label">Name</span>
        <input className="input" value={values.name} placeholder="ACME External Q3" onChange={(e) => onChange({ name: e.target.value })} />
      </label>
      <label className="field">
        <span className="label">Client</span>
        <input className="input" value={values.client} placeholder="ACME Corp" onChange={(e) => onChange({ client: e.target.value })} />
      </label>
      <div className="field">
        <span className="label">Type</span>
        <Seg
          label="Type"
          value={values.kind}
          options={KIND_OPTIONS}
          onChange={(kind) => onChange(kind === 'mobile' ? { kind, vpnProfileId: '' } : { kind })}
        />
      </div>

      {isCode ? (
        <label className="field">
          <span className="label">
            Source <span className="opt">(git URL or local folder)</span>
          </span>
          <input className="input mono" value={values.source} placeholder="https://github.com/org/repo" onChange={(e) => onChange({ source: e.target.value })} />
        </label>
      ) : isMobile ? (
        <div className="field">
          <span className="label">App binary</span>
          <p className="text-[11px] text-faint">Add the APK, AAB or IPA under Assessment files. It is staged in the container and reviewed statically.</p>
        </div>
      ) : (
        <>
          <ListField
            label="Scope"
            hint="domains, wildcards, CIDRs"
            value={values.scope}
            placeholder={'*.example.com\n10.0.0.0/24'}
            onChange={(scope) => onChange({ scope })}
          />
          <ListField
            label="Targets"
            hint="concrete URLs or IPs"
            value={values.targets}
            placeholder="https://app.example.com"
            onChange={(targets) => onChange({ targets })}
          />
          <ListField
            label="Exclusions"
            hint="hosts, wildcards, CIDRs or URLs, optional"
            value={values.exclusions}
            placeholder={'admin.example.com\n10.0.0.5'}
            onChange={(exclusions) => onChange({ exclusions })}
          />
        </>
      )}

      <div className="field">
        <span className="label">Execution server</span>
        <Select label="Execution server" value={values.serverId} onChange={(serverId) => onChange({ serverId })} options={lookups.serverOptions} />
      </div>
      <div className="field">
        <span className="label">
          Egress proxy <span className="opt">(optional)</span>
        </span>
        <Select
          label="Egress proxy"
          value={values.proxyId}
          disabled={!!values.vpnProfileId}
          onChange={(proxyId) => onChange(proxyId ? { proxyId, vpnProfileId: '' } : { proxyId })}
          options={lookups.proxyOptions}
        />
      </div>
      <div className="field">
        <span className="label">
          VPN <span className="opt">(optional)</span>
        </span>
        <Select
          label="VPN"
          value={values.vpnProfileId}
          disabled={!!values.proxyId || isMobile}
          onChange={(vpnProfileId) => onChange(vpnProfileId ? { vpnProfileId, proxyId: '' } : { vpnProfileId })}
          options={lookups.vpnOptions}
        />
      </div>
      <EgressNote
        proxyId={values.proxyId}
        vpnProfileId={values.vpnProfileId}
        mobile={isMobile}
        server={lookups.server(values.serverId)}
        local={!values.serverId}
      />

      <div className="field">
        <span className="label">
          Additional hosts <span className="opt">(mobile device or pivot, optional)</span>
        </span>
        {isMobile ? <MobileDeviceHint /> : null}
        <AdditionalHosts
          value={values.servers}
          executionId={values.serverId}
          lookups={lookups}
          onChange={(servers) => onChange({ servers })}
        />
      </div>

      <div className="field">
        <span className="label">Model</span>
        <ModelSelect
          provider={values.provider}
          model={values.model}
          lookups={lookups}
          onChange={(provider, model) => onChange({ provider, model })}
        />
      </div>

      <div className="field">
        <span className="label">Noise profile</span>
        <Seg label="Noise profile" value={values.noiseProfile} options={NOISE_OPTIONS} onChange={(noiseProfile) => onChange({ noiseProfile })} />
        <p className="mt-1 text-[11px] text-faint">{noiseHint(values.noiseProfile)}</p>
      </div>

      <div className="field">
        <span className="label">Interception mode</span>
        <Seg
          label="Interception mode"
          value={values.interceptionMode}
          options={INTERCEPTION_OPTIONS}
          onChange={(interceptionMode) => onChange({ interceptionMode })}
        />
      </div>

      <label className="field">
        <span className="label">Rules of engagement</span>
        <textarea className="textarea" value={values.roe} rows={2} placeholder="Testing window, no-DoS, exclusions…" onChange={(e) => onChange({ roe: e.target.value })} />
      </label>
      <label className="field">
        <span className="label">
          Engagement brief <span className="opt">(handed to the agents)</span>
        </span>
        <textarea className="textarea" value={values.brief} rows={4} placeholder="What to focus on, what to skip, the objective…" onChange={(e) => onChange({ brief: e.target.value })} />
      </label>
    </>
  );
}
