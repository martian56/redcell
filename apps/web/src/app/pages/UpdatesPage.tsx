import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import type { ImageInfo, ReleaseNote, UpdateCheck, UpdateChecks, UpdateRecord } from '@redcell/api-client';
import {
  useCheckReleases,
  useKaliInfo,
  useMobileInfo,
  useMe,
  useReleases,
  useSelfUpdate,
  useUpdateChecks,
  useUpdateHistory,
  useUpdateStatus,
} from '@/features/hooks';
import { Dialog } from '@/components/ui/Dialog';
import { Icon } from '@/components/ui/Icon';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Markdown } from '@/components/ui/Markdown';
import { Spinner } from '@/components/ui/primitives';
import { toast } from '@/components/ui/toast';
import { shortDate, timeAgo } from '@/lib/format';
import { useUrlState } from '@/lib/urlState';
import { compareVersions, plainVersion } from '@/lib/versions';

const OLDER_PAGE = 8;
const RECENT_MS = 15 * 60_000;

const list = {
  parse: (raw: string) => raw.split(',').filter(Boolean),
  serialize: (v: string[]) => v.join(','),
};

const pageParam = {
  parse: (raw: string) => {
    const n = Number.parseInt(raw, 10);
    return Number.isFinite(n) && n > 0 ? n : undefined;
  },
};

function vtag(v: string | null | undefined) {
  if (!v) return '-';
  return v === 'dev' ? 'dev' : `v${plainVersion(v)}`;
}

function when(iso: string | null | undefined) {
  if (!iso) return '-';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '-';
  return `${shortDate(iso)}, ${d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
}

function toggle(values: string[], value: string) {
  return values.includes(value) ? values.filter((v) => v !== value) : [...values, value];
}

function errorText(e: unknown) {
  const detail = (e as { detail?: unknown } | null)?.detail;
  return typeof detail === 'string' ? detail : e instanceof Error ? e.message : 'Something went wrong';
}

function CheckBadge({ level }: { level: UpdateCheck['level'] }) {
  if (level === 'ok')
    return (
      <span className="badge ok">
        <span className="hd ok" />
        OK
      </span>
    );
  if (level === 'warn')
    return (
      <span className="badge warn">
        <span className="hd warn" />
        Heads up
      </span>
    );
  return (
    <span className="badge off">
      <span className="hd un" />
      Unknown
    </span>
  );
}

function ResultBadge({ status }: { status: UpdateRecord['status'] }) {
  if (status === 'succeeded')
    return (
      <span className="badge ok">
        <span className="hd ok" />
        Updated
      </span>
    );
  if (status === 'unconfirmed')
    return (
      <span className="badge warn">
        <span className="hd warn" />
        Not confirmed
      </span>
    );
  if (status === 'failed')
    return (
      <span className="badge bad">
        <span className="hd bad" />
        Failed
      </span>
    );
  return (
    <span className="badge off">
      <span className="updspin" />
      Running
    </span>
  );
}

function CommandBlock({ command }: { command: string }) {
  return <Markdown className="upd-cmd">{`\`\`\`bash\n${command}\n\`\`\``}</Markdown>;
}

function Progress({ rec, lost }: { rec: UpdateRecord; lost: boolean }) {
  const running = rec.status === 'running';
  const unconfirmed = rec.status === 'unconfirmed';
  const noMarks = rec.steps.every((s) => s.state === 'pending');
  const filesSkipped = rec.steps.some((s) => s.key === 'files' && s.state === 'skipped');
  const rows: { key: string; label: string; state: 'idle' | 'active' | 'done' | 'err' | 'skipped' }[] = [
    { key: 'start', label: 'Start the updater', state: 'done' },
    ...rec.steps.map((s) => ({
      key: s.key,
      label: s.label,
      state:
        s.state === 'done'
          ? ('done' as const)
          : s.state === 'failed'
            ? ('err' as const)
            : s.state === 'skipped'
              ? ('skipped' as const)
              : s.state === 'active' && running
                ? ('active' as const)
                : rec.status === 'succeeded'
                  ? ('done' as const)
                  : ('idle' as const),
    })),
  ];
  if (running && lost) rows.push({ key: 'reconnect', label: 'Wait for REDCELL to come back', state: 'active' });
  if (rec.status === 'succeeded' || unconfirmed)
    rows.push({ key: 'end', label: `Running ${vtag(rec.toVersion)}`, state: 'done' });

  return (
    <div className="upd-progress" aria-live="polite">
      <div className="updsteps">
        {rows.map((r) => (
          <div key={r.key} className={`updstep ${r.state}`}>
            <span className="updstep-dot">
              {r.state === 'done' ? (
                <Icon name="check" size={12} />
              ) : r.state === 'err' ? (
                '!'
              ) : r.state === 'active' ? (
                <span className="updspin" />
              ) : (
                ''
              )}
            </span>
            <span className="updstep-label">{r.label}</span>
            {r.state === 'skipped' ? <span className="badge off">Skipped</span> : null}
          </div>
        ))}
      </div>
      {filesSkipped ? (
        <p className="fd upd-note">
          The install files could not be refreshed, so this update used the files already on the server.
        </p>
      ) : null}
      {running && noMarks && !lost ? (
        <p className="fd upd-note">Waiting for the updater to report its first step.</p>
      ) : null}
      {running && lost ? (
        <p className="fd upd-note">REDCELL is restarting. This page reconnects on its own.</p>
      ) : null}
      {rec.status === 'failed' && rec.error ? <pre className="upd-error">{rec.error}</pre> : null}
      {unconfirmed && rec.error ? <p className="upd-warn">{rec.error}</p> : null}
    </div>
  );
}

function UpdateCard({
  checks,
  checksError,
  onRetryChecks,
  target,
  current,
  updateAvailable,
  isAdmin,
  rec,
  showProgress,
  lost,
  starting,
  onStart,
}: {
  checks: UpdateChecks | undefined;
  checksError: boolean;
  onRetryChecks: () => void;
  target: string | null | undefined;
  current: string;
  updateAvailable: boolean;
  isAdmin: boolean;
  rec: UpdateRecord | null | undefined;
  showProgress: boolean;
  lost: boolean;
  starting: boolean;
  onStart: () => void;
}) {
  const running = rec?.status === 'running';
  const title = running
    ? `Updating to ${vtag(rec?.toVersion)}`
    : showProgress && rec?.status === 'succeeded'
      ? `Updated to ${vtag(rec.toVersion)}`
      : showProgress && rec?.status === 'unconfirmed'
        ? `Updated to ${vtag(rec.toVersion)}, not fully confirmed`
        : showProgress && rec?.status === 'failed'
          ? 'The update failed'
          : updateAvailable
            ? `Update to ${vtag(target)}`
            : 'Update';

  let blocked: string | null = null;
  if (!updateAvailable) blocked = current === 'dev' ? null : 'You are on the latest version.';
  else if (!isAdmin) blocked = 'Only an admin can start an update.';
  else if (checks && !checks.canUpdate) blocked = checks.reason;

  return (
    <div className="card">
      <div className="card-h">
        <h3>{title}</h3>
        {running ? <span className="cs">· started by {rec?.startedBy}</span> : null}
      </div>
      <div className="card-b">
        {showProgress && rec ? (
          <>
            <Progress rec={rec} lost={lost} />
            {rec.status === 'succeeded' || rec.status === 'unconfirmed' ? (
              <div className="upd-actions">
                <span className="fd">Reload the page to load the new version of the console.</span>
                <button type="button" className="btn pri sm" onClick={() => window.location.reload()}>
                  Reload page
                </button>
              </div>
            ) : null}
          </>
        ) : null}

        {!running && checks && !checks.selfUpdate ? (
          <div className="upd-manual">
            <p className="fd">{checks.reason} Run these commands on the server instead:</p>
            <CommandBlock command={checks.manualCommand} />
          </div>
        ) : null}

        {!running && checks?.selfUpdate && updateAvailable ? (
          <>
            <div className="upd-checks">
              {checks.checks.map((c) => (
                <div className="formrow" key={c.key}>
                  <div>
                    <div className="ft">{c.title}</div>
                    <div className="fd">{c.detail}</div>
                  </div>
                  <CheckBadge level={c.level} />
                </div>
              ))}
            </div>
            <div className="upd-actions">
              {blocked ? <span className="fd">{blocked}</span> : <span className="fd">REDCELL restarts during the update. It usually takes a few minutes.</span>}
              <button type="button" className="btn pri sm" disabled={!!blocked || starting} onClick={onStart}>
                {starting ? <Spinner className="h-3 w-3" /> : <Icon name="download" />}
                Update to {vtag(target)}
              </button>
            </div>
          </>
        ) : null}

        {!running && checks?.selfUpdate && !updateAvailable && !(showProgress && rec) ? (
          <p className="fd upd-plain">{current === 'dev' ? 'Development builds do not track releases.' : 'You are on the latest version.'}</p>
        ) : null}

        {!checks && checksError ? (
          <div className="upd-actions">
            <span className="fd">Could not load the update checks.</span>
            <button type="button" className="btn sm" onClick={onRetryChecks}>
              Try again
            </button>
          </div>
        ) : !checks ? (
          <div className="grid h-16 place-items-center">
            <Spinner />
          </div>
        ) : null}
      </div>
    </div>
  );
}

function ImageBadge({ info }: { info: ImageInfo }) {
  return info.differs === true ? (
    <span className="badge warn">
      <span className="hd warn" />
      Different version
    </span>
  ) : info.differs === false ? (
    <span className="badge ok">
      <span className="hd ok" />
      Matches
    </span>
  ) : (
    <span className="badge off">
      <span className="hd un" />
      Unknown
    </span>
  );
}

function ImageStatus({ info }: { info: ImageInfo }) {
  const nextDiffers =
    info.latestReleaseExpects && info.expected && compareVersions(info.latestReleaseExpects, info.expected) !== 0;
  return (
    <>
      <div className="upd-kv">
        <div>
          <span className="k">Image</span>
          <span className="v mono">{info.image}</span>
        </div>
        <div>
          <span className="k">In use</span>
          <span className="v mono">{info.inUse ?? 'Unknown'}</span>
        </div>
        <div>
          <span className="k">This release expects</span>
          <span className="v mono">{info.expected ?? 'Unknown'}</span>
        </div>
        {nextDiffers ? (
          <div>
            <span className="k">The latest release expects</span>
            <span className="v mono">{info.latestReleaseExpects}</span>
          </div>
        ) : null}
      </div>
      {info.detail ? <p className="fd upd-note">{info.detail}</p> : null}
      {info.differs && info.pullCommand ? (
        <div className="upd-manual">
          <p className="fd">Pull the image again on the server to get the expected version:</p>
          <CommandBlock command={info.pullCommand} />
        </div>
      ) : null}
    </>
  );
}

function ImageCard({
  title,
  about,
  what,
  query,
}: {
  title: string;
  about: string;
  what: string;
  query: ReturnType<typeof useKaliInfo>;
}) {
  return (
    <div className="card">
      <div className="card-h">
        <h3>{title}</h3>
        <span className="cs">· {about}</span>
        <span className="rt">{query.data ? <ImageBadge info={query.data} /> : null}</span>
      </div>
      <div className="card-b">
        {query.data ? (
          <ImageStatus info={query.data} />
        ) : loadFailed(query) ? (
          <LoadError what={what} onRetry={query.refetch} />
        ) : (
          <p className="fd">Loading…</p>
        )}
      </div>
    </div>
  );
}

function ReleaseItem({ r, open, onToggle }: { r: ReleaseNote; open: boolean; onToggle: () => void }) {
  return (
    <div className={`upd-rel${open ? ' open' : ''}`}>
      <button type="button" className="upd-rel-h" aria-expanded={open} onClick={onToggle}>
        <Icon name={open ? 'chevronDown' : 'chevronRight'} className="upd-rel-caret" />
        <span className="upd-rel-v mono">{vtag(r.version)}</span>
        {r.name && plainVersion(r.name) !== r.version ? <span className="upd-rel-n">{r.name}</span> : null}
        <span className="upd-rel-d">{r.publishedAt ? shortDate(r.publishedAt) : ''}</span>
      </button>
      {open ? (
        <div className="upd-rel-b">
          {r.body.trim() ? <Markdown>{r.body}</Markdown> : <p className="fd">No notes for this release.</p>}
          <a className="upd-rel-link" href={r.url} target="_blank" rel="noopener noreferrer">
            View on GitHub
          </a>
        </div>
      ) : null}
    </div>
  );
}

export function UpdatesPage() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const releases = useReleases();
  const check = useCheckReleases();
  const checks = useUpdateChecks();
  const history = useUpdateHistory();
  const kali = useKaliInfo();
  const mobile = useMobileInfo();
  const start = useSelfUpdate();

  const [startedId, setStartedId] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const status = useUpdateStatus(!!startedId);
  const rec = status.data?.update ?? null;
  const running = rec?.status === 'running';
  const lost = (running || !!startedId) && status.isError;

  const [hidden, setHidden] = useUrlState<string[]>('hide', { default: [], ...list, history: 'replace' });
  const [opened, setOpened] = useUrlState<string[]>('open', { default: [], ...list, history: 'replace' });
  const [olderPage, setOlderPage] = useUrlState<number>('older', { default: 1, ...pageParam });
  const [shownError, setShownError] = useUrlState<string>('error', { default: '', history: 'replace' });

  const runningId = useRef<string | null>(null);
  useEffect(() => {
    if (!rec) return;
    if (rec.status === 'running') {
      runningId.current = rec.id;
      return;
    }
    if (runningId.current !== rec.id) return;
    runningId.current = null;
    void qc.invalidateQueries({ queryKey: ['system'] });
    if (rec.id === startedId) setStartedId(null);
    if (rec.status === 'succeeded') toast(`Updated to ${vtag(rec.toVersion)}`, 'success');
    else if (rec.status === 'unconfirmed') toast(`Updated to ${vtag(rec.toVersion)}, not fully confirmed`, 'error');
    else toast('The update failed', 'error');
  }, [rec, qc, startedId]);

  const finishedRecently =
    !!rec?.finishedAt && Date.now() - new Date(rec.finishedAt).getTime() < RECENT_MS && rec.status !== 'running';
  const showProgress = !!rec && (startedId ? rec.id === startedId : running || finishedRecently);

  const info = releases.data;
  const current = status.data?.current ?? info?.current ?? '';
  const all = info?.releases ?? [];
  const isDev = current === 'dev';
  const newer = isDev ? [] : all.filter((r) => compareVersions(r.version, current) > 0);
  const older = isDev ? all : all.filter((r) => compareVersions(r.version, current) <= 0);
  const pages = Math.max(1, Math.ceil(older.length / OLDER_PAGE));
  const page = Math.min(olderPage, pages);
  const olderSlice = older.slice((page - 1) * OLDER_PAGE, page * OLDER_PAGE);
  const updateAvailable = !isDev && newer.length > 0;

  const onCheck = async () => {
    try {
      const r = await check.mutateAsync();
      if (r.error) toast(r.error, 'error');
      else toast(r.updateAvailable ? `${vtag(r.latest)} is available` : 'You are on the latest version', 'success');
    } catch (e) {
      toast(`Could not check for updates: ${errorText(e)}`, 'error');
    }
  };

  const onStart = async () => {
    setConfirming(false);
    try {
      const r = await start.mutateAsync();
      setStartedId(r.id ?? null);
      runningId.current = r.id ?? null;
      void status.refetch();
    } catch (e) {
      toast(`Could not start the update: ${errorText(e)}`, 'error');
      void qc.invalidateQueries({ queryKey: ['system', 'update'] });
    }
  };

  const warnings = (checks.data?.checks ?? []).filter((c) => c.level !== 'ok');

  return (
    <div className="wrap">
      <div className="card">
        <div className="card-h">
          <h3>Version</h3>
          <span className="rt">
            {isDev ? (
              <span className="badge off">Development build</span>
            ) : updateAvailable ? (
              <span className="badge warn">
                <span className="hd warn" />
                Update available
              </span>
            ) : info && !info.error ? (
              <span className="badge ok">
                <span className="hd ok" />
                Up to date
              </span>
            ) : null}
          </span>
        </div>
        <div className="card-b">
          <div className="upd-stats">
            <div>
              <span className="k">Installed</span>
              <span className="v mono">{current ? vtag(current) : '-'}</span>
            </div>
            <div>
              <span className="k">Latest release</span>
              <span className="v mono">{info?.latest ? vtag(info.latest) : '-'}</span>
            </div>
            <div>
              <span className="k">Last checked</span>
              <span className="v" title={when(info?.checkedAt)}>
                {info?.checkedAt ? timeAgo(info.checkedAt) : 'Not yet'}
              </span>
            </div>
            <div className="upd-stats-act">
              <button type="button" className="btn sm" disabled={check.isPending} onClick={() => void onCheck()}>
                {check.isPending ? <Spinner className="h-3 w-3" /> : <Icon name="updates" />}
                Check now
              </button>
            </div>
          </div>
          {info?.error ? (
            <p className="upd-warn">
              {info.error}
              {all.length ? ' Showing what was found at the last successful check.' : ''}
            </p>
          ) : null}
          {releases.isError ? <p className="upd-warn">Could not load release information from the API.</p> : null}
        </div>
      </div>

      <UpdateCard
        checks={checks.data}
        checksError={checks.isError}
        onRetryChecks={() => void checks.refetch()}
        target={checks.data?.target ?? info?.latest}
        current={current}
        updateAvailable={updateAvailable}
        isAdmin={me?.role === 'admin'}
        rec={rec}
        showProgress={showProgress}
        lost={lost}
        starting={start.isPending}
        onStart={() => setConfirming(true)}
      />

      {newer.length ? (
        <div className="card">
          <div className="card-h">
            <h3>What's new</h3>
            <span className="cs">
              · {newer.length} release{newer.length === 1 ? '' : 's'} since {vtag(current)}
            </span>
          </div>
          <div className="card-b upd-rels">
            {newer.map((r) => (
              <ReleaseItem
                key={r.tag}
                r={r}
                open={!hidden.includes(r.tag)}
                onToggle={() => setHidden(toggle(hidden, r.tag))}
              />
            ))}
          </div>
        </div>
      ) : null}

      <ImageCard
        title="Kali image"
        about="runs the tools for local sessions"
        what="the Kali image status"
        query={kali}
      />
      <ImageCard
        title="Mobile image"
        about="runs the tools for mobile sessions on this server"
        what="the mobile image status"
        query={mobile}
      />

      {older.length ? (
        <div className="card">
          <div className="card-h">
            <h3>{isDev ? 'Releases' : 'Earlier releases'}</h3>
            <span className="cs">· {older.length}</span>
          </div>
          <div className="card-b upd-rels">
            {olderSlice.map((r) => (
              <ReleaseItem
                key={r.tag}
                r={r}
                open={opened.includes(r.tag)}
                onToggle={() => setOpened(toggle(opened, r.tag))}
              />
            ))}
            {pages > 1 ? (
              <div className="upd-pager">
                <button type="button" className="btn sm" disabled={page <= 1} onClick={() => setOlderPage(page - 1)}>
                  <Icon name="chevronLeft" />
                  Newer
                </button>
                <span className="meta">
                  Page {page} of {pages}
                </span>
                <button type="button" className="btn sm" disabled={page >= pages} onClick={() => setOlderPage(page + 1)}>
                  Older
                  <Icon name="chevronRight" />
                </button>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      <div className="card">
        <div className="card-h">
          <h3>Update history</h3>
        </div>
        <div className="card-b" style={{ padding: '12px 2px 4px' }}>
          <table className="tbl tbl-cards upd-hist">
            <thead>
              <tr>
                <th>When</th>
                <th>Version</th>
                <th>Started by</th>
                <th>Result</th>
                <th className="tright" />
              </tr>
            </thead>
            <tbody>
              {loadFailed(history) ? (
                <tr>
                  <td colSpan={5}>
                    <LoadError what="the update history" onRetry={history.refetch} />
                  </td>
                </tr>
              ) : (history.data ?? []).length === 0 ? (
                <tr>
                  <td colSpan={5} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    {history.isLoading ? 'Loading…' : 'No updates from the console yet.'}
                  </td>
                </tr>
              ) : (
                (history.data ?? []).map((h) => (
                  <HistoryRow
                    key={h.id}
                    h={h}
                    open={shownError === h.id}
                    onToggle={() => setShownError(shownError === h.id ? '' : h.id)}
                  />
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <Dialog
        open={confirming}
        onClose={() => setConfirming(false)}
        title={`Update to ${vtag(checks.data?.target ?? info?.latest)}`}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setConfirming(false)}>
              Cancel
            </button>
            <button type="button" className="btn pri" disabled={start.isPending} onClick={() => void onStart()}>
              {warnings.length ? 'Update anyway' : 'Start update'}
            </button>
          </>
        }
      >
        <div className="upd-confirm">
          <p>REDCELL downloads the new images, upgrades the database and restarts. The console is unreachable for a short while.</p>
          {warnings.length ? (
            <ul>
              {warnings.map((w) => (
                <li key={w.key}>
                  <span className="ft">{w.title}.</span> {w.detail}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </Dialog>
    </div>
  );
}

function HistoryRow({ h, open, onToggle }: { h: UpdateRecord; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr>
        <td className="meta" data-label="When">
          {when(h.startedAt)}
        </td>
        <td className="mono" data-label="Version">
          <span>
            {vtag(h.fromVersion)} <span className="meta">to</span> {h.toVersion ? vtag(h.toVersion) : 'latest'}
          </span>
        </td>
        <td className="meta" data-label="Started by">
          {h.startedBy || '-'}
        </td>
        <td data-label="Result">
          <ResultBadge status={h.status} />
        </td>
        <td className="tright">
          {h.error ? (
            <button type="button" className="btn sm ghost" aria-expanded={open} onClick={onToggle}>
              {open ? 'Hide error' : 'Show error'}
            </button>
          ) : null}
        </td>
      </tr>
      {open && h.error ? (
        <tr className="upd-hist-err">
          <td colSpan={5}>
            <pre className="upd-error">{h.error}</pre>
          </td>
        </tr>
      ) : null}
    </>
  );
}
