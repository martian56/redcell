import type { ReactNode } from 'react';
import type { ProxyHealth, ServerStatus, VpnProfile } from '@redcell/api-client';

export function Section({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <h3 className="font-mono text-[11px] font-bold uppercase tracking-[0.14em] text-muted">{title}</h3>
        {action ? <div className="ml-auto">{action}</div> : null}
      </div>
      {children}
    </section>
  );
}

export function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <span className="font-mono text-[9.5px] uppercase tracking-wider text-faint">{label}</span>
      <span className="break-words font-mono text-[12px] text-text">{value}</span>
    </div>
  );
}

export function serverTone(status: ServerStatus): string {
  return status === 'connected'
    ? 'var(--color-live)'
    : status === 'error' || status === 'offline'
      ? 'var(--color-crit)'
      : status === 'provisioning'
        ? 'var(--color-med)'
        : 'var(--color-faint)';
}

export function proxyTone(status: ProxyHealth): string {
  return status === 'healthy'
    ? 'var(--color-live)'
    : status === 'dead'
      ? 'var(--color-crit)'
      : 'var(--color-faint)';
}

export function vpnTone(profile: VpnProfile): string {
  return profile.connectedSessions.length
    ? 'var(--color-live)'
    : profile.status === 'failed'
      ? 'var(--color-crit)'
      : 'var(--color-faint)';
}

export const th =
  'sticky top-0 z-10 bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-b border-border';
