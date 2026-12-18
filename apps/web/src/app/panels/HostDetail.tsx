import { useEffect, useMemo, useRef, type KeyboardEvent, type ReactNode } from 'react';
import type { Host } from '@redcell/api-client';
import { cn } from '@/lib/cn';
import { LOOT_KIND_TONE as KIND_TONE } from '@/lib/loot';
import { timeAgo } from '@/lib/format';
import { useUI } from '@/store/ui';
import { useWorkspace } from '@/store/workspace';
import { useCoverageHosts, useFindings, useLoot } from '@/features/hooks';
import { coverageForHost, findingsForHost, lootForHost } from '@/features/hostMatch';
import { SeverityTag } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';

const th =
  'bg-bg2 px-3 py-2 text-left font-mono text-[9.5px] font-bold uppercase tracking-wider text-faint border-y border-border';

const chip = 'rounded bg-elev px-1.5 py-0.5 text-[10px] text-muted';

function revealFindings() {
  const ws = useWorkspace.getState();
  const holder = Object.entries(ws.tiles).find(([, t]) => t.panels.includes('findings'));
  if (!holder) ws.showPanel('findings');
  else if (holder[1].active !== 'findings') ws.setActive(holder[0], 'findings');
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="font-mono text-[11px] text-faint">{label}</dt>
      <dd className="min-w-0 text-xs text-muted">{children}</dd>
    </>
  );
}

function onActivate(fn: () => void) {
  return (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      fn();
    }
  };
}

export function HostDetail({ host, sessionId, onBack }: { host: Host; sessionId: string | null; onBack: () => void }) {
  const selection = useUI((s) => s.selection);
  const select = useUI((s) => s.select);
  const { data: findings } = useFindings(sessionId);
  const { data: loot } = useLoot(sessionId);
  const { data: coverage } = useCoverageHosts(sessionId);
  const backRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    backRef.current?.focus();
  }, [host.id]);

  const matched = useMemo(() => findingsForHost(findings ?? [], host), [findings, host]);
  const hostLoot = useMemo(() => lootForHost(loot ?? [], host), [loot, host]);
  const cov = useMemo(() => coverageForHost(coverage ?? [], host), [coverage, host]);

  const openFinding = (id: string) => {
    select({ type: 'finding', id });
    revealFindings();
  };

  return (
    <div
      className="flex h-full flex-col"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation();
          onBack();
        }
      }}
    >
      <div className="flex flex-none items-center gap-2 border-b border-border bg-bg2 px-3 py-1.5">
        <button
          ref={backRef}
          type="button"
          onClick={onBack}
          className="flex h-7 flex-none items-center gap-1 rounded px-1.5 font-mono text-[11px] text-muted hover:bg-elev hover:text-text"
        >
          <Icon name="chevronLeft" size={12} />
          Hosts
        </button>
        <span className="min-w-0 flex-1 truncate font-mono text-xs text-text" data-tip={host.host}>
          {host.host}
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-4 gap-y-1.5 px-3 py-2.5">
          <Row label="IP">
            <span className="font-mono">{host.ip ?? '-'}</span>
          </Row>
          <Row label="Source">
            <span className="font-mono text-[11px]">{host.source}</span>
          </Row>
          {host.tech.length > 0 && (
            <Row label="Tech">
              <div className="flex flex-wrap gap-1">
                {host.tech.map((t) => (
                  <span key={t} className={chip}>{t}</span>
                ))}
              </div>
            </Row>
          )}
          {cov && (
            <Row label="Coverage">
              <span className="inline-flex items-center gap-1.5">
                <span
                  className="inline-block h-2 w-2 rounded-full"
                  style={{ background: cov.tested ? 'var(--green)' : 'var(--red)' }}
                />
                {cov.tested ? 'Tested' : 'Not tested'}
                {cov.hits > 0 && <span className="font-mono text-faint">{cov.hits} hits</span>}
                {cov.lastTested && <span className="font-mono text-faint">last {timeAgo(cov.lastTested)}</span>}
              </span>
            </Row>
          )}
          {cov && cov.tools.length > 0 && (
            <Row label="Tools">
              <div className="flex flex-wrap gap-1">
                {cov.tools.map((t) => (
                  <span key={t} className={chip}>{t}</span>
                ))}
              </div>
            </Row>
          )}
        </dl>

        {host.ports.length > 0 && (
          <table className="w-full border-collapse text-xs" aria-label="Ports">
            <thead>
              <tr>
                <th className={th}>Port</th>
                <th className={th}>Service</th>
                <th className={th}>Version</th>
              </tr>
            </thead>
            <tbody>
              {host.ports.map((p) => (
                <tr key={`${p.port}-${p.service}`} className="border-b border-border">
                  <td className="px-3 py-2 font-mono tabular-nums text-text">{p.port}</td>
                  <td className="px-3 py-2">
                    {p.service ? <span className={chip}>{p.service}</span> : <span className="text-faint">-</span>}
                  </td>
                  <td className="px-3 py-2 font-mono text-[11px] text-faint">{p.version ?? ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {matched.length > 0 && (
          <table className="w-full border-collapse text-xs" aria-label="Findings on this host">
            <thead>
              <tr>
                <th className={th}>Sev</th>
                <th className={th}>Finding</th>
                <th className={th}>Status</th>
              </tr>
            </thead>
            <tbody>
              {matched.map((f) => {
                const active = selection?.type === 'finding' && selection.id === f.id;
                return (
                  <tr
                    key={f.id}
                    tabIndex={0}
                    onClick={() => openFinding(f.id)}
                    onKeyDown={onActivate(() => openFinding(f.id))}
                    className={cn(
                      'cursor-pointer border-b border-border hover:bg-panel2 focus-visible:bg-panel2 focus-visible:outline-offset-[-2px]',
                      active && 'bg-panel2',
                      f.status === 'dismissed' && 'opacity-50',
                    )}
                  >
                    <td className="px-3 py-2"><SeverityTag sev={f.severity} cvss={f.cvss} /></td>
                    <td className="px-3 py-2">
                      <div className="text-text">{f.title}</div>
                      <div className="truncate font-mono text-[11px] text-faint">{f.location}</div>
                    </td>
                    <td className={cn('px-3 py-2 font-mono text-[11px]', f.status === 'verified' ? 'font-bold text-live' : 'text-faint')}>
                      {f.status}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}

        {hostLoot.length > 0 && (
          <table className="w-full border-collapse text-xs" aria-label="Loot from this host">
            <thead>
              <tr>
                <th className={th}>Kind</th>
                <th className={th}>Label</th>
                <th className={th}>Source</th>
              </tr>
            </thead>
            <tbody>
              {hostLoot.map((l) => (
                <tr key={l.id} className="border-b border-border">
                  <td className="px-3 py-2">
                    <span
                      className="rounded-[4px] px-2 py-0.5 font-mono text-[10px] font-bold uppercase"
                      style={{
                        color: KIND_TONE[l.kind],
                        backgroundColor: `color-mix(in srgb, ${KIND_TONE[l.kind]} 16%, transparent)`,
                      }}
                    >
                      {l.kind}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-text">{l.label}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-muted">{l.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
