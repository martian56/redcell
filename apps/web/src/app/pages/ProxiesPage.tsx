import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { Proxy, ProxyHealth } from '@redcell/api-client';
import { useCreateProxy, useProxies, useTestProxy } from '@/features/hooks';
import { Button } from '@/components/ui/primitives';
import { LoadError, loadFailed } from '@/components/ui/LoadError';
import { Dialog } from '@/components/ui/Dialog';
import { Field, FormError, GroupField, Segmented, TextInput } from '@/components/ui/fields';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { useFormError } from '@/lib/useFormError';
import { onActivate } from './shared';
import { Icon } from '@/components/ui/Icon';

function proxyBadge(status: ProxyHealth) {
  if (status === 'healthy')
    return (
      <span className="badge ok">
        <span className="hd ok" />
        Healthy
      </span>
    );
  return (
    <span className="badge off">
      <span className={`hd ${status === 'dead' ? 'bad' : 'un'}`} />
      {status === 'dead' ? 'Dead' : 'Unknown'}
    </span>
  );
}

export function ProxiesPage() {
  const nav = useNavigate();
  const query = useProxies();
  const { data: proxies, isLoading } = query;
  const create = useCreateProxy();
  const test = useTestProxy();
  const [open, setOpen] = useState(false);
  const { error, setError, startForm, closeForm, startSubmit } = useFormError();

  const runTest = async (id: string) => {
    try {
      const r = await test.mutateAsync(id);
      toast(
        r.ok ? `Healthy (${r.latencyMs ?? '?'} ms, egress ${r.egressIp ?? '?'})` : `Proxy dead: ${r.error ?? 'unknown'}`,
        r.ok ? 'success' : 'error',
      );
    } catch {
      return;
    }
  };
  const [form, setForm] = useState<{
    label: string;
    url: string;
    kind: Proxy['kind'];
    auth: 'open' | 'credentials';
    username: string;
    password: string;
  }>({ label: '', url: '', kind: 'http', auth: 'open', username: '', password: '' });

  const openForm = () => {
    startForm();
    setOpen(true);
  };

  const dismiss = () => {
    closeForm();
    setOpen(false);
  };

  const submit = async () => {
    if (!form.label.trim()) {
      setError('Give the proxy a label.');
      return;
    }
    if (!form.url.trim()) {
      setError('Enter the URL of the proxy.');
      return;
    }
    const { isLatest, isShown } = startSubmit();
    try {
      await create.mutateAsync({
        label: form.label.trim(),
        url: form.url.trim(),
        kind: form.kind,
        auth: form.auth,
        username: form.auth === 'credentials' ? form.username : undefined,
        password: form.auth === 'credentials' ? form.password : undefined,
      });
    } catch (err) {
      const reason = errorDetail(err) ?? 'Could not add the proxy.';
      if (isShown()) setError(reason);
      else toast(reason, 'error');
      return;
    }
    toast('Proxy added', 'success');
    if (!isLatest()) return;
    setOpen(false);
    setForm({ label: '', url: '', kind: 'http', auth: 'open', username: '', password: '' });
  };

  const list = proxies ?? [];

  return (
    <div className="wrap">
      <div className="filters">
        <div className="grow" />
        <button type="button" className="btn pri sm" onClick={openForm}>
          <Icon name="plus" />
          Add proxy
        </button>
      </div>
      <div className="card">
        <div className="card-b" style={{ padding: '12px 2px 4px' }}>
          <table className="tbl tbl-cards">
            <thead>
              <tr>
                <th>Label</th>
                <th>Endpoint</th>
                <th>Kind</th>
                <th>Status</th>
                <th>Latency</th>
                <th className="tright" />
              </tr>
            </thead>
            <tbody>
              {loadFailed(query) ? (
                <tr>
                  <td colSpan={6}>
                    <LoadError what="the proxies" onRetry={query.refetch} />
                  </td>
                </tr>
              ) : isLoading ? (
                <tr>
                  <td colSpan={6} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    Loading proxies…
                  </td>
                </tr>
              ) : list.length === 0 ? (
                <tr>
                  <td colSpan={6} className="meta" style={{ padding: '22px', textAlign: 'center' }}>
                    No proxies yet. Add one, then test that it forwards traffic.
                  </td>
                </tr>
              ) : (
                list.map((p) => (
                  <tr
                    key={p.id}
                    className="row"
                    tabIndex={0}
                    onClick={() => nav(`/proxies/${p.id}`)}
                    onKeyDown={onActivate(() => nav(`/proxies/${p.id}`))}
                  >
                    <td>
                      <span className="nn" style={{ fontWeight: 510 }}>
                        {p.label}
                      </span>
                    </td>
                    <td className="mono meta" data-label="Endpoint">
                      {p.url}
                    </td>
                    <td data-label="Kind">
                      <span className="kind" style={{ textTransform: 'uppercase' }}>
                        {p.kind}
                      </span>
                    </td>
                    <td data-label="Status">{proxyBadge(p.status)}</td>
                    <td className="mono meta" data-label="Latency">
                      {p.latencyMs ? `${p.latencyMs} ms` : '-'}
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
        onClose={dismiss}
        title="Add proxy"
        footer={
          <>
            <Button onClick={dismiss}>Cancel</Button>
            <Button variant="primary" disabled={create.isPending} onClick={submit}>
              Add
            </Button>
          </>
        }
      >
        <div className="grid gap-3.5">
          <Field label="Label">
            <TextInput
              autoFocus
              value={form.label}
              placeholder="residential-eu-2"
              onChange={(e) => setForm((f) => ({ ...f, label: e.target.value }))}
            />
          </Field>
          <Field label="URL">
            <TextInput
              value={form.url}
              placeholder="http://host:8080 or socks5://host:1080"
              onChange={(e) => setForm((f) => ({ ...f, url: e.target.value }))}
            />
          </Field>
          <GroupField label="Kind">
            <Segmented
              value={form.kind}
              options={[
                { value: 'http', label: 'HTTP' },
                { value: 'https', label: 'HTTPS' },
                { value: 'socks5', label: 'SOCKS5' },
              ]}
              onChange={(v) => setForm((f) => ({ ...f, kind: v }))}
            />
          </GroupField>
          <GroupField label="Auth">
            <Segmented
              value={form.auth}
              options={[
                { value: 'open', label: 'Open' },
                { value: 'credentials', label: 'Credentials' },
              ]}
              onChange={(v) => setForm((f) => ({ ...f, auth: v }))}
            />
          </GroupField>
          {form.auth === 'credentials' ? (
            <div className="grid grid-cols-2 gap-3.5">
              <Field label="Username">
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
          <FormError message={error} />
        </div>
      </Dialog>
    </div>
  );
}
