import type { Session, VpnTunnelStatus } from '@redcell/api-client';
import { useDisconnectVpn, useReconnectVpn, useSessionVpnWatch, useVpnProfile } from '@/features/hooks';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';

export const VPN_WORD: Record<VpnTunnelStatus, string> = {
  connecting: 'Connecting',
  connected: 'Connected',
  reconnecting: 'Reconnecting',
  failed: 'Failed',
  disconnected: 'Off',
};

export function useSessionVpn(session: Session, live: boolean) {
  const { data: watched } = useSessionVpnWatch(session.id, live);
  const { data: profile } = useVpnProfile(session.vpnProfileId ?? null);
  const state = (watched ?? session).vpnState;
  const current = state && state.profileId === session.vpnProfileId ? state : undefined;
  const kept = !!current?.kept;
  const active = (live || kept) && !!current && current.status !== 'disconnected';
  // A run keeps the tunnel it started with, also after another profile was picked for the next run.
  const canReconnect = active || (live && !!state && state.status !== 'disconnected');
  const status: VpnTunnelStatus = active && current ? current.status : 'disconnected';
  return {
    name: profile?.name ?? 'VPN',
    status,
    active,
    canReconnect,
    kept,
    interface: active ? current?.interface : undefined,
    tunnelIp: active ? current?.tunnelIp : undefined,
    routes: active ? (current?.routes ?? []) : [],
    failed: current?.status === 'failed',
    error: current?.status === 'failed' ? current.error : undefined,
  };
}

export function VpnDetails({
  sessionId,
  live,
  vpn,
}: {
  sessionId: string;
  live: boolean;
  vpn: ReturnType<typeof useSessionVpn>;
}) {
  const reconnect = useReconnectVpn();
  const disconnect = useDisconnectVpn();
  const { active, canReconnect, kept } = vpn;
  const rows: [string, string][] = [
    ['Profile', vpn.name],
    ['Status', VPN_WORD[vpn.status]],
    ...(vpn.interface ? ([['Interface', vpn.interface]] as [string, string][]) : []),
    ...(vpn.tunnelIp ? ([['Tunnel IP', vpn.tunnelIp]] as [string, string][]) : []),
    ...(vpn.routes.length ? ([['Routes', vpn.routes.join(', ')]] as [string, string][]) : []),
  ];

  const run = async (action: 'reconnect' | 'disconnect') => {
    const m = action === 'reconnect' ? reconnect : disconnect;
    try {
      await m.mutateAsync(sessionId);
      toast(action === 'reconnect' ? 'Reconnecting the VPN' : 'Disconnecting the VPN', 'success');
    } catch (err) {
      toast(errorDetail(err) ?? `Could not ${action} the VPN`, 'error');
    }
  };

  return (
    <>
      <dl className="m-0 flex flex-col gap-1.5 text-[12.5px]">
        {rows.map(([k, v]) => (
          <div key={k} className="flex items-baseline justify-between gap-4">
            <dt className="text-faint">{k}</dt>
            <dd className="m-0 truncate text-right text-text tab phone:whitespace-normal phone:wrap-anywhere">{v}</dd>
          </div>
        ))}
      </dl>
      {vpn.error ? <p className="mt-2 mb-0 text-[11.5px] text-crit">{vpn.error}</p> : null}
      {kept && active ? (
        <p className="mt-2 mb-0 text-[11.5px] text-faint">
          Kept up after the run while shells or listeners are open on the tunnel.
        </p>
      ) : null}
      {!live && !kept ? (
        <p className="mt-2 mb-0 text-[11.5px] text-faint">The VPN connects when a run starts.</p>
      ) : null}
      <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
        <button
          type="button"
          className="btn sm phone:min-h-[var(--rc-tap-min)]!"
          style={{ flex: 1, justifyContent: 'center' }}
          disabled={!canReconnect || reconnect.isPending}
          onClick={() => void run('reconnect')}
        >
          Reconnect
        </button>
        <button
          type="button"
          className="btn sm phone:min-h-[var(--rc-tap-min)]!"
          style={{ flex: 1, justifyContent: 'center' }}
          disabled={!active || disconnect.isPending}
          onClick={() => void run('disconnect')}
        >
          Disconnect
        </button>
      </div>
    </>
  );
}
