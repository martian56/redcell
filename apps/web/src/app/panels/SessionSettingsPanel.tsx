import { useEffect, useRef, useState } from 'react';
import type { Session, SessionSettingsValues } from '@redcell/api-client';
import { useRuns, useSession, useUpdateSession } from '@/features/hooks';
import { useUI } from '@/store/ui';
import { Empty, Spinner } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { useIsMobile } from '@/lib/useIsMobile';
import { SessionSettingsForm } from '../session/SessionSettingsForm';
import { AssessmentFiles } from '../session/AssessmentFiles';
import { changedPatch, same, toUpdate, useSettingsLookups, valuesOf } from '../session/fields';
import { useStartRun } from '../session/useStartRun';
import { VpnDetails, useSessionVpn } from '../session/VpnDetails';

function VpnSection({ session }: { session: Session }) {
  const { data: runs } = useRuns(session.id);
  const live = !!runs?.some((r) => r.status === 'running' || r.status === 'paused');
  const current = useSessionVpn(session, live);
  const vpn = current.failed ? { ...current, status: 'failed' as const } : current;
  return (
    <section aria-label="VPN status" className="mb-4 rounded-[var(--radius)] border border-border bg-panel2 p-3">
      <div className="label mb-2">VPN</div>
      <VpnDetails sessionId={session.id} live={live} vpn={vpn} />
    </section>
  );
}

export function SessionSettingsPanel() {
  const isMobile = useIsMobile();
  const sessionId = useUI((s) => s.activeSessionId);
  const query = useSession(sessionId);
  const { data: session } = query;
  const update = useUpdateSession();
  const lookups = useSettingsLookups();
  const { start, pending: starting } = useStartRun(sessionId);
  const [values, setValues] = useState<SessionSettingsValues | null>(null);
  const [saved, setSaved] = useState<SessionSettingsValues | null>(null);
  const [error, setError] = useState<string | null>(null);
  const alertRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (error) alertRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [error]);

  const server = session ? valuesOf(session) : null;
  if (server && (!saved || !same(server, saved))) {
    setValues(values && saved && !same(values, saved) ? values : server);
    setSaved(server);
  }

  if (!sessionId) return <Empty>No active session.</Empty>;
  if (loadFailed(query)) return <LoadError what="the session" onRetry={query.refetch} />;
  if (!session || !values || !saved) return <div className="grid h-full place-items-center"><Spinner /></div>;

  const planning = session.status === 'planning';
  const patch = changedPatch(saved, values);
  const dirty = Object.keys(patch).length > 0;

  const save = async () => {
    if (!dirty) return true;
    setError(null);
    try {
      const next = valuesOf(await update.mutateAsync({ id: session.id, input: toUpdate(patch) }));
      setSaved(next);
      setValues(next);
      return true;
    } catch (err) {
      setError(errorDetail(err) ?? 'The settings could not be saved.');
      return false;
    }
  };

  const onSave = async () => {
    if (await save()) toast(planning ? 'Settings saved. The planner sees them on its next turn.' : 'Settings saved', 'success');
  };

  const onStart = async () => {
    if (await save()) await start();
  };

  return (
    <div className="flex h-full flex-col" data-unsaved={dirty}>
      <div className="min-h-0 flex-1 overflow-auto px-4 pb-4 pt-4">
        <div className="mx-auto w-full max-w-xl">
          {isMobile && session.vpnProfileId ? <VpnSection session={session} /> : null}
          {!planning ? (
            <p className="mb-4 text-[12px] text-faint">
              Changes apply to the next run. Name, client, exclusions and interception mode apply right away.
            </p>
          ) : null}
          <SessionSettingsForm
            values={values}
            lookups={lookups}
            onChange={(p) => {
              setError(null);
              setValues((v) => (v ? { ...v, ...p } : v));
            }}
          />
          <AssessmentFiles sessionId={session.id} />
          {error ? (
            <div
              ref={alertRef}
              role="alert"
              className="mb-3 rounded-[var(--radius)] border border-crit bg-panel2 px-3 py-2 text-[11.5px] text-crit"
            >
              {error}
            </div>
          ) : null}
        </div>
      </div>
      <div className="flex-none border-t border-border px-4 py-3">
        <div className="mx-auto flex w-full max-w-xl gap-2">
          {planning ? (
            <button
              type="button"
              className="btn pri"
              style={{ flex: 1, justifyContent: 'center' }}
              disabled={starting || update.isPending}
              onClick={() => void onStart()}
            >
              Start run
            </button>
          ) : null}
          <button
            type="button"
            className={planning ? 'btn' : 'btn pri'}
            style={planning ? undefined : { flex: 1, justifyContent: 'center' }}
            disabled={!dirty || update.isPending}
            onClick={() => void onSave()}
          >
            Save
          </button>
          {dirty ? (
            <button
              type="button"
              className="btn ghost"
              disabled={update.isPending}
              onClick={() => {
                setError(null);
                setValues(saved);
              }}
            >
              Discard
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
