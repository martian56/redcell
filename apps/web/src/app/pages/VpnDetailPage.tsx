import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useRemoveVpnProfile, useServers, useTestVpnProfile, useUpdateVpnProfile, useVpnProfile } from '@/features/hooks';
import { Button, Empty, Spinner, StatusDot } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Field, TextInput } from '@/components/ui/fields';
import { Select } from '@/components/ui/Dropdown';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';
import { errorDetail, errorStatus } from '@/lib/errors';
import { PageShell } from './PageShell';
import { vpnTone } from './parts';
import {
  ConfigField,
  ConfigInput,
  VPN_KIND_LABEL,
  VPN_STATUS_REFRESH_MS,
  VpnLastTest,
  vpnEndpoint,
  vpnLiveRoutes,
  vpnLiveTunnels,
  vpnSessionNames,
} from './VpnPage';
import type { VpnTestResult } from '@redcell/api-client';

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <span className="font-mono text-[9.5px] uppercase tracking-wider text-faint">{label}</span>
      <span className="break-words font-mono text-[12px] text-text">{value}</span>
    </div>
  );
}

export function VpnDetailPage() {
  const { id = '' } = useParams();
  const nav = useNavigate();
  const [confirm, confirmDialog] = useConfirm();
  const query = useVpnProfile(id, VPN_STATUS_REFRESH_MS);
  const { data: profile, isLoading, error } = query;
  const { data: servers } = useServers();
  const test = useTestVpnProfile();
  const update = useUpdateVpnProfile();
  const remove = useRemoveVpnProfile();
  const [result, setResult] = useState<VpnTestResult | null>(null);
  const [serverId, setServerId] = useState('');
  const [edit, setEdit] = useState(false);
  const [form, setForm] = useState({ name: '', username: '', password: '', config: '' });

  if (loadFailed(query) && errorStatus(error) !== 404) return <LoadError what="the VPN profile" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!profile) return <Empty>VPN profile not found.</Empty>;

  const isOpenVpn = profile.kind === 'openvpn';
  const testServer = (servers ?? []).find((s) => s.id === serverId);

  const runTest = async () => {
    try {
      const r = await test.mutateAsync({ id: profile.id, serverId: serverId || undefined });
      setResult(r);
      toast(r.ok ? `Connected (tunnel address ${r.tunnelIp ?? '?'})` : `VPN failed: ${r.error ?? 'unknown'}`, r.ok ? 'success' : 'error');
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not test the VPN', 'error');
    }
  };

  const startEdit = () => {
    setForm({ name: profile.name, username: profile.username ?? '', password: '', config: '' });
    setEdit(true);
  };

  const saveEdit = async () => {
    try {
      await update.mutateAsync({
        id: profile.id,
        input: {
          name: form.name.trim(),
          ...(isOpenVpn ? { username: form.username.trim() } : {}),
          ...(isOpenVpn && form.password ? { password: form.password } : {}),
          ...(form.config.trim() ? { config: form.config } : {}),
        },
      });
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not save the VPN profile', 'error');
      return;
    }
    setEdit(false);
    setResult(null);
    toast('VPN profile updated', 'success');
  };

  const del = async () => {
    try {
      await remove.mutateAsync(profile.id);
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not remove the VPN profile', 'error');
      return;
    }
    toast('VPN profile removed', 'success');
    nav('/vpn');
  };

  const s = profile.summary;
  const connected = profile.connectedSessions.length > 0;
  const routes = connected ? vpnLiveRoutes(profile) : profile.routes;

  const askDelete = () =>
    confirm({
      title: 'Delete VPN profile',
      body: `Delete "${profile.name}"? Its saved config and credentials are removed too. This cannot be undone.`,
      action: 'Delete',
      run: () => void del(),
    });

  return (
    <PageShell title={profile.name} subtitle={`${VPN_KIND_LABEL[profile.kind]} ${vpnEndpoint(profile)}`}>
      <div className="grid max-w-[860px] gap-4 p-5">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button"
            onClick={() => nav('/vpn')}
            className="flex items-center gap-1.5 rounded-[var(--radius)] px-2 py-1.5 text-xs font-semibold text-muted hover:bg-panel hover:text-text"
          >
            <Icon name="chevronLeft" size={15} />
            VPN
          </button>
          <div className="min-w-0 flex-1 truncate text-[13px] font-semibold text-text">{profile.name}</div>
          <Button variant="primary" disabled={test.isPending} onClick={() => void runTest()}>
            {test.isPending ? 'Testing…' : 'Test connection'}
          </Button>
          <Button onClick={askDelete}>Delete</Button>
        </div>
        <div className="rounded-[var(--radius)] border border-border bg-bg2 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Connection</div>
            <span className="inline-flex items-center gap-2 font-mono text-[11px]">
              <StatusDot color={vpnTone(profile)} glow={connected} />
              {connected ? `Connected in ${vpnSessionNames(profile)}` : <VpnLastTest profile={profile} />}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Fact label="Tunnel IP" value={(connected ? vpnLiveTunnels(profile) : profile.tunnelIp) || '-'} />
            <Fact label="Routes" value={routes.length ? routes.join(', ') : '-'} />
            <Fact label="Last check" value={profile.lastCheck ? new Date(profile.lastCheck).toLocaleString() : 'never'} />
            <Fact label="Sessions" value={String(profile.sessions)} />
          </div>
          <div className="mt-4 grid gap-1.5 sm:max-w-[320px]">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Test on</span>
            <Select
              label="Test on"
              value={serverId}
              onChange={setServerId}
              options={[
                { value: '', label: 'Local (this host)' },
                ...(servers ?? []).map((sv) => ({ value: sv.id, label: sv.name })),
              ]}
            />
            {testServer && testServer.vpnReady === false ? (
              <span className="text-[11px] text-crit">This server has no tun device, so a VPN cannot start there.</span>
            ) : null}
          </div>
          {profile.status === 'failed' && profile.lastError ? (
            <div className="mt-3 rounded-[var(--radius)] border border-crit bg-panel2 px-3 py-2 font-mono text-[11px] text-crit">
              {profile.lastError}
            </div>
          ) : null}
          {result?.output ? (
            <pre className="mt-3 max-h-40 overflow-auto rounded-[var(--radius)] border border-border2 bg-black p-3 font-mono text-[11px] leading-relaxed text-muted">
{result.output}
            </pre>
          ) : (
            <div className="mt-3 text-[11px] text-faint">
              Run "Test connection" to bring the tunnel up in a short lived Kali container and read back its address and
              routes.
            </div>
          )}
        </div>

        <div className="rounded-[var(--radius)] border border-border bg-bg2 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Configuration</div>
            {!edit ? (
              <button
                type="button"
                onClick={startEdit}
                className="text-[11px] font-semibold text-muted hover:text-text phone:inline-flex phone:min-h-[var(--rc-tap-min)] phone:min-w-[var(--rc-tap-min)] phone:items-center phone:justify-center"
              >
                Edit
              </button>
            ) : null}
          </div>
          {!edit ? (
            <>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <Fact label="Name" value={profile.name} />
                <Fact label="Type" value={VPN_KIND_LABEL[profile.kind]} />
                <Fact label="Endpoint" value={vpnEndpoint(profile)} />
                <Fact label="Protocol" value={(s.protocol ?? '-').toUpperCase()} />
                {isOpenVpn ? (
                  <>
                    <Fact label="Inline" value={s.inline.length ? s.inline.join(', ') : 'none'} />
                    <Fact
                      label="Credentials"
                      value={profile.username ? `${profile.username}${profile.hasPassword ? ' (password encrypted)' : ''}` : 'none'}
                    />
                    <Fact label="Default route" value={s.redirectGateway ? 'through the VPN' : 'unchanged'} />
                  </>
                ) : (
                  <>
                    <Fact label="Address" value={s.addresses.length ? s.addresses.join(', ') : '-'} />
                    <Fact label="Allowed IPs" value={s.allowedIps.length ? s.allowedIps.join(', ') : '-'} />
                    <Fact label="DNS" value={s.dns.length ? s.dns.join(', ') : 'unchanged'} />
                  </>
                )}
              </div>
              {s.warnings.length ? (
                <div className="mt-3 grid gap-1">
                  {s.warnings.map((w) => (
                    <span key={w} className="text-[11px] text-faint">
                      {w}
                    </span>
                  ))}
                </div>
              ) : null}
            </>
          ) : (
            <div className="grid gap-3.5">
              <Field label="Name">
                <TextInput value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
              </Field>
              {isOpenVpn ? (
                <div className="grid grid-cols-2 gap-3.5">
                  <Field label="Username">
                    <TextInput value={form.username} onChange={(e) => setForm((f) => ({ ...f, username: e.target.value }))} />
                  </Field>
                  <Field label="Password" hint="Blank keeps the existing one.">
                    <TextInput type="password" value={form.password} onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))} />
                  </Field>
                </div>
              ) : null}
              <ConfigField label="Replace config" hint="Blank keeps the current file.">
                <ConfigInput
                  value={form.config}
                  onChange={(config) => setForm((f) => ({ ...f, config }))}
                  placeholder={`Paste a new ${VPN_KIND_LABEL[profile.kind]} config to replace the current one`}
                />
              </ConfigField>
              <div className="flex items-center gap-2">
                <Button variant="primary" disabled={update.isPending || !form.name.trim()} onClick={() => void saveEdit()}>
                  Save
                </Button>
                <Button onClick={() => setEdit(false)}>Cancel</Button>
              </div>
            </div>
          )}
        </div>
      </div>
      {confirmDialog}
    </PageShell>
  );
}
