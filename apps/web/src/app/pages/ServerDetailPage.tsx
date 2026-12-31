import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useRemoveServer, useServer, useTestServer, useUpdateServer } from '@/features/hooks';
import { Button, Empty, Spinner, StatusDot } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Field, FormError, Segmented, TextInput } from '@/components/ui/fields';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';
import { changedFields } from '@/lib/changedFields';
import { errorDetail, errorStatus } from '@/lib/errors';
import { useFormError } from '@/lib/useFormError';
import { PageShell } from './PageShell';
import { serverTone } from './parts';
import type { ServerTestResult } from '@redcell/api-client';

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <span className="font-mono text-[9.5px] uppercase tracking-wider text-faint">{label}</span>
      <span className="break-words font-mono text-[12px] text-text">{value}</span>
    </div>
  );
}

export function ServerDetailPage() {
  const { id = '' } = useParams();
  const nav = useNavigate();
  const [confirm, confirmDialog] = useConfirm();
  const query = useServer(id);
  const { data: server, isLoading, error } = query;
  const test = useTestServer();
  const update = useUpdateServer();
  const remove = useRemoveServer();
  const [result, setResult] = useState<ServerTestResult | null>(null);

  const [edit, setEdit] = useState(false);
  const { error: saveError, setError: setSaveError, startForm, closeForm, startSubmit } = useFormError();
  const [form, setForm] = useState({ name: '', host: '', region: '', username: '', authMethod: 'key' as 'key' | 'password', password: '', privateKey: '' });
  const [initial, setInitial] = useState(form);

  if (loadFailed(query) && errorStatus(error) !== 404) return <LoadError what="the server" onRetry={query.refetch} />;
  if (isLoading) return <div className="grid h-full place-items-center"><Spinner /></div>;
  if (!server) return <Empty>Server not found.</Empty>;

  const runTest = async () => {
    try {
      const r = await test.mutateAsync(server.id);
      setResult(r);
      toast(r.ok ? `Connected (${r.latencyMs ?? '?'} ms)` : `Connection failed: ${r.error ?? 'unknown'}`, r.ok ? 'success' : 'error');
    } catch {
      return;
    }
  };

  const startEdit = () => {
    const values = {
      name: server.name,
      host: server.host,
      region: server.region ?? '',
      username: server.username ?? 'root',
      authMethod: 'key' as const,
      password: '',
      privateKey: '',
    };
    setInitial(values);
    setForm(values);
    startForm();
    setEdit(true);
  };

  const cancelEdit = () => {
    closeForm();
    setEdit(false);
  };

  const saveEdit = async () => {
    const { isLatest, isShown } = startSubmit();
    try {
      await update.mutateAsync({
        id: server.id,
        input: {
          ...changedFields(initial, form, ['name', 'host', 'region', 'username']),
          ...(form.authMethod === 'password' && form.password ? { authMethod: 'password', password: form.password } : {}),
          ...(form.authMethod === 'key' && form.privateKey ? { authMethod: 'key', privateKey: form.privateKey } : {}),
        },
      });
    } catch (err) {
      const reason = errorDetail(err) ?? 'Could not save the server.';
      if (isShown()) setSaveError(reason);
      else toast(reason, 'error');
      return;
    }
    setResult(null);
    toast('Server updated', 'success');
    if (isLatest()) setEdit(false);
  };

  const del = async () => {
    try {
      await remove.mutateAsync(server.id);
    } catch {
      return;
    }
    toast('Server removed', 'success');
    nav('/servers');
  };

  const askDelete = () =>
    confirm({
      title: 'Delete server',
      body: `Delete "${server.name}"? Its saved SSH credentials are removed too. This cannot be undone.`,
      action: 'Delete',
      run: () => void del(),
    });

  return (
    <PageShell
      title={server.name}
      subtitle={`${server.username ?? 'root'}@${server.host}${server.region ? ` · ${server.region}` : ''}`}
      actions={
        <>
          <button type="button"
            onClick={() => nav('/servers')}
            className="flex items-center gap-1.5 rounded-[var(--radius)] px-2 py-1.5 text-xs font-semibold text-muted hover:bg-panel hover:text-text"
          >
            <Icon name="chevronLeft" size={15} />
            Servers
          </button>
          <Button variant="primary" disabled={test.isPending} onClick={() => void runTest()}>
            {test.isPending ? 'Testing…' : 'Test connection'}
          </Button>
          <Button onClick={askDelete}>Delete</Button>
        </>
      }
    >
      <div className="grid max-w-[860px] gap-4 p-5">
        <div className="rounded-[var(--radius)] border border-border bg-bg2 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Connection</div>
            <span className="inline-flex items-center gap-2 font-mono text-[11px]">
              <StatusDot color={serverTone(server.status)} glow={server.status === 'connected'} />
              {server.status}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Fact label="Latency" value={server.latencyMs != null ? `${server.latencyMs} ms` : '-'} />
            <Fact label="Last check" value={server.lastCheck ? new Date(server.lastCheck).toLocaleString() : 'never'} />
            <Fact label="Running sessions" value={String(server.runningSessions)} />
            <Fact label="Auth" value="stored (encrypted)" />
            <Fact
              label="VPN"
              value={server.vpnReady == null ? 'not tested' : server.vpnReady ? 'ready (tun device found)' : 'no tun device'}
            />
          </div>
          {server.status === 'error' && server.lastError ? (
            <div className="mt-3 rounded-[var(--radius)] border border-crit bg-panel2 px-3 py-2 font-mono text-[11px] text-crit">
              {server.lastError}
            </div>
          ) : null}
          {result?.output ? (
            <pre className="mt-3 max-h-48 overflow-auto rounded-[var(--radius)] border border-border2 bg-black p-3 font-mono text-[11px] leading-relaxed text-muted">
{result.output}
            </pre>
          ) : (
            <div className="mt-3 text-[11px] text-faint">
              Run "Test connection" to SSH in and confirm reachability, then read back the host facts below.
            </div>
          )}
        </div>

        <div className="rounded-[var(--radius)] border border-border bg-bg2 p-4">
          <div className="mb-3 font-mono text-[10px] uppercase tracking-[0.14em] text-faint">Host</div>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Fact label="Host" value={server.host} />
            <Fact label="Username" value={server.username ?? 'root'} />
            <Fact label="Region" value={server.region || '-'} />
            <Fact label="IP" value={server.ip || '-'} />
            <Fact label="OS" value={server.os || '-'} />
            <Fact label="CPU" value={server.cpu != null ? `${server.cpu} cores` : '-'} />
            <Fact label="RAM" value={server.ramGb != null ? `${server.ramGb} GB` : '-'} />
            <Fact label="Added" value={new Date(server.createdAt).toLocaleDateString()} />
          </div>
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
            <div className="text-[11px] text-faint">Edit to change host, credentials, or region. Saving marks the server unchecked until you test it again.</div>
          ) : (
            <div className="grid gap-3.5">
              <Field label="Name">
                <TextInput value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
              </Field>
              <Field label="Host">
                <TextInput value={form.host} onChange={(e) => setForm((f) => ({ ...f, host: e.target.value }))} />
              </Field>
              <Field label="Region">
                <TextInput value={form.region} onChange={(e) => setForm((f) => ({ ...f, region: e.target.value }))} />
              </Field>
              <Field label="SSH username">
                <TextInput value={form.username} onChange={(e) => setForm((f) => ({ ...f, username: e.target.value }))} />
              </Field>
              <Field label="Replace credential (optional)">
                <Segmented
                  value={form.authMethod}
                  options={[
                    { value: 'key', label: 'Private key' },
                    { value: 'password', label: 'Password' },
                  ]}
                  onChange={(v) => setForm((f) => ({ ...f, authMethod: v }))}
                />
              </Field>
              {form.authMethod === 'password' ? (
                <Field label="New password" hint="Leave blank to keep the existing credential.">
                  <TextInput type="password" value={form.password} onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))} />
                </Field>
              ) : (
                <Field label="New private key" hint="Leave blank to keep the existing credential.">
                  <textarea
                    value={form.privateKey}
                    onChange={(e) => setForm((f) => ({ ...f, privateKey: e.target.value }))}
                    rows={3}
                    placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                    className="w-full rounded-[var(--radius)] border border-border2 bg-bg px-3 py-2 font-mono text-[12px] text-text outline-none placeholder:text-faint focus:border-accent"
                  />
                </Field>
              )}
              <FormError message={saveError} />
              <div className="flex items-center gap-2">
                <Button variant="primary" disabled={update.isPending} onClick={() => void saveEdit()}>
                  Save
                </Button>
                <Button onClick={cancelEdit}>Cancel</Button>
              </div>
            </div>
          )}
        </div>
      </div>
      {confirmDialog}
    </PageShell>
  );
}
