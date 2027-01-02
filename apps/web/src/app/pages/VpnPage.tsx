import { useRef, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import type { VpnKind, VpnProfile } from '@redcell/api-client';
import { useCreateVpnProfile, useTestVpnProfile, useVpnProfiles } from '@/features/hooks';
import { Button } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Dialog } from '@/components/ui/Dialog';
import { Field, GroupField, Segmented, TextInput } from '@/components/ui/fields';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { timeAgo } from '@/lib/format';
import { useNow } from '@/lib/useNow';
import { onActivate } from './shared';
import { Icon } from '@/components/ui/Icon';

export const VPN_KIND_LABEL: Record<VpnKind, string> = { openvpn: 'OpenVPN', wireguard: 'WireGuard' };

export const VPN_STATUS_REFRESH_MS = 20_000;

export function vpnSessionNames(p: VpnProfile): string {
  return p.connectedSessions.map((s) => s.name).join(', ');
}

export function vpnLiveTunnels(p: VpnProfile): string {
  return p.connectedSessions.flatMap((s) => s.tunnelIp ?? []).join(', ');
}

export function vpnLiveRoutes(p: VpnProfile): string[] {
  return [...new Set(p.connectedSessions.flatMap((s) => s.routes))];
}

export function VpnLastTest({ profile }: { profile: VpnProfile }) {
  const now = useNow(!!profile.lastCheck);
  if (profile.status === 'unchecked') return 'Not tested';
  const result = profile.status === 'failed' ? 'Last test failed' : 'Last test passed';
  return profile.lastCheck ? `${result}, ${timeAgo(profile.lastCheck, now)}` : result;
}

function VpnBadge({ profile }: { profile: VpnProfile }) {
  if (profile.connectedSessions.length)
    return (
      <>
        <span className="badge ok">
          <span className="hd ok" />
          Connected
        </span>{' '}
        <span className="meta">{vpnSessionNames(profile)}</span>
      </>
    );
  return (
    <span className="badge off">
      <span className={`hd ${profile.status === 'failed' ? 'bad' : 'un'}`} />
      <VpnLastTest profile={profile} />
    </span>
  );
}

export function vpnEndpoint(p: VpnProfile): string {
  const host = p.summary.remoteHost ?? '-';
  return p.summary.remotePort ? `${host}:${p.summary.remotePort}` : host;
}

export function detectVpnKind(text: string): VpnKind | null {
  if (/^\s*\[(interface|peer)\]\s*$/im.test(text)) return 'wireguard';
  if (/^\s*(client|remote)\b/im.test(text)) return 'openvpn';
  return null;
}

export function ConfigInput({
  value,
  onChange,
  onFile,
  placeholder,
}: {
  value: string;
  onChange: (text: string) => void;
  onFile?: (name: string) => void;
  placeholder?: string;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  return (
    <div className="grid gap-2">
      <textarea
        className="textarea mono"
        rows={6}
        spellCheck={false}
        value={value}
        placeholder={placeholder ?? 'Paste the .ovpn file or the WireGuard .conf here'}
        onChange={(e) => onChange(e.target.value)}
      />
      <button
        type="button"
        className="btn sm ghost"
        style={{ borderStyle: 'dashed', borderColor: 'var(--line)', justifyContent: 'center' }}
        onClick={() => fileRef.current?.click()}
      >
        <Icon name="upload" />
        Upload file
      </button>
      <input
        ref={fileRef}
        type="file"
        accept=".ovpn,.conf,.txt"
        aria-label="VPN config file"
        style={{ display: 'none' }}
        onChange={async (e) => {
          const file = e.target.files?.[0];
          e.target.value = '';
          if (!file) return;
          onChange(await file.text());
          onFile?.(file.name);
        }}
      />
    </div>
  );
}

export function ConfigField({ label = 'Config', hint, children }: { label?: string; hint?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">{label}</span>
      {children}
      {hint ? <span className="text-[11px] text-faint">{hint}</span> : null}
    </div>
  );
}

const EMPTY = { name: '', kind: 'openvpn' as VpnKind, config: '', username: '', password: '' };

export function VpnPage() {
  const nav = useNavigate();
  const query = useVpnProfiles(VPN_STATUS_REFRESH_MS);
  const { data: profiles, isLoading } = query;
  const create = useCreateVpnProfile();
  const test = useTestVpnProfile();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY);

  const runTest = async (id: string) => {
    try {
      const r = await test.mutateAsync({ id });
      toast(
        r.ok ? `Connected (tunnel address ${r.tunnelIp ?? '?'})` : `VPN failed: ${r.error ?? 'unknown'}`,
        r.ok ? 'success' : 'error',
      );
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not test the VPN', 'error');
    }
  };

  const setConfig = (config: string) =>
    setForm((f) => ({ ...f, config, kind: detectVpnKind(config) ?? f.kind }));

  const submit = async () => {
    if (!form.name.trim() || !form.config.trim()) return;
    try {
      await create.mutateAsync({
        name: form.name.trim(),
        kind: form.kind,
        config: form.config,
        username: form.kind === 'openvpn' && form.username.trim() ? form.username.trim() : undefined,
        password: form.kind === 'openvpn' && form.password ? form.password : undefined,
      });
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not add the VPN profile', 'error');
      return;
    }
    setOpen(false);
    setForm(EMPTY);
    toast('VPN profile added', 'success');
  };

  const list = profiles ?? [];

  return (
    <div className="wrap">
      <div className="filters">
        <div className="grow" />
        <button type="button" className="btn pri sm" onClick={() => setOpen(true)}>
          <Icon name="plus" />
          Add VPN
        </button>
      </div>
      <div className="card">
        <div className="card-b" style={{ padding: '12px 2px 4px' }}>
          <table className="tbl tbl-cards">
            <thead>
              <tr>
                <th>Name</th>
                <th>Endpoint</th>
                <th>Type</th>
                <th>Status</th>
                <th>Tunnel</th>
                <th className="tright" />
              </tr>
            </thead>
            <tbody>
              {loadFailed(query) ? (
                <tr>
                  <td colSpan={6}>
                    <LoadError what="the VPN profiles" onRetry={query.refetch} />
                  </td>
                </tr>
              ) : isLoading ? (
                <tr>
                  <td colSpan={6} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    Loading VPN profiles…
                  </td>
                </tr>
              ) : list.length === 0 ? (
                <tr>
                  <td colSpan={6} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    No VPN profiles yet. Add the .ovpn or WireGuard file from your lab, then test that it connects.
                  </td>
                </tr>
              ) : (
                list.map((p) => (
                  <tr
                    key={p.id}
                    className="row"
                    tabIndex={0}
                    onClick={() => nav(`/vpn/${p.id}`)}
                    onKeyDown={onActivate(() => nav(`/vpn/${p.id}`))}
                  >
                    <td>
                      <span className="nn" style={{ fontWeight: 510 }}>
                        {p.name}
                      </span>
                    </td>
                    <td className="mono meta" data-label="Endpoint">
                      {vpnEndpoint(p)}
                    </td>
                    <td data-label="Type">
                      <span className="kind">{VPN_KIND_LABEL[p.kind]}</span>
                    </td>
                    <td data-label="Status">
                      <VpnBadge profile={p} />
                    </td>
                    <td className="mono meta" data-label="Tunnel">
                      {vpnLiveTunnels(p) || '-'}
                    </td>
                    <td className="tright" onClick={(e) => e.stopPropagation()}>
                      <button type="button" className="btn sm ghost" disabled={test.isPending} onClick={() => void runTest(p.id)}>
                        Test
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title="Add VPN"
        footer={
          <>
            <Button onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="primary" disabled={create.isPending || !form.name.trim() || !form.config.trim()} onClick={submit}>
              Add
            </Button>
          </>
        }
      >
        <div className="grid gap-3.5">
          <Field label="Name">
            <TextInput
              autoFocus
              value={form.name}
              placeholder="HackTheBox EU"
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            />
          </Field>
          <GroupField label="Type">
            <Segmented
              value={form.kind}
              options={[
                { value: 'openvpn', label: 'OpenVPN' },
                { value: 'wireguard', label: 'WireGuard' },
              ]}
              onChange={(v) => setForm((f) => ({ ...f, kind: v }))}
            />
          </GroupField>
          <ConfigField hint="Keys and passwords are encrypted and never shown again. Scripts in the file never run.">
            <ConfigInput
              value={form.config}
              onChange={setConfig}
              onFile={(name) => setForm((f) => (f.name.trim() ? f : { ...f, name: name.replace(/\.(ovpn|conf|txt)$/i, '') }))}
            />
          </ConfigField>
          {form.kind === 'openvpn' ? (
            <div className="grid grid-cols-2 gap-3.5">
              <Field label="Username" hint="Only if the config asks for one.">
                <TextInput value={form.username} onChange={(e) => setForm((f) => ({ ...f, username: e.target.value }))} />
              </Field>
              <Field label="Password">
                <TextInput
                  type="password"
                  value={form.password}
                  onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))}
                />
              </Field>
            </div>
          ) : null}
        </div>
      </Dialog>
    </div>
  );
}
