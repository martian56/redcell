import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type SessionKind, type SessionSettingsValues } from '@redcell/api-client';
import { SessionSettingsForm } from './SessionSettingsForm';
import type { SettingsLookups } from './fields';

const client = createMockClient();

vi.mock('@/lib/api', () => ({ useApi: () => client }));

const lookups: SettingsLookups = {
  models: [],
  ready: [],
  servers: [],
  serverOptions: [{ value: '', label: 'Local (this host)' }],
  proxyOptions: [{ value: '', label: 'Direct (no proxy)' }],
  vpnOptions: [{ value: '', label: 'No VPN' }],
  serverName: () => 'Local (this host)',
  proxyName: () => 'Direct',
  vpnName: () => 'No VPN',
  server: () => undefined,
};

const base: SessionSettingsValues = {
  name: 'Acme',
  client: 'Acme',
  kind: 'network',
  source: '',
  scope: ['*.example.com'],
  targets: ['https://app.example.com'],
  exclusions: ['admin.example.com'],
  serverId: '',
  proxyId: '',
  vpnProfileId: '',
  servers: [],
  provider: '',
  model: '',
  noiseProfile: 'balanced',
  interceptionMode: 'autonomous',
  roe: '',
  brief: '',
};

function renderForm(values: SessionSettingsValues, onChange = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrap = (v: SessionSettingsValues) => (
    <QueryClientProvider client={qc}>
      <SessionSettingsForm values={v} onChange={onChange} lookups={lookups} />
    </QueryClientProvider>
  );
  const view = render(wrap(values));
  return { ...view, onChange, rerenderValues: (next: SessionSettingsValues) => view.rerender(wrap(next)) };
}

describe('SessionSettingsForm exclusions', () => {
  it('renders Exclusions after Scope and Targets and emits normalized updates', () => {
    const { onChange, rerenderValues } = renderForm(base);
    const scope = screen.getByLabelText(/^Scope/);
    const targets = screen.getByLabelText(/^Targets/);
    const exclusions = screen.getByLabelText(/^Exclusions/) as HTMLTextAreaElement;

    expect(scope.compareDocumentPosition(targets) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(targets.compareDocumentPosition(exclusions) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(exclusions.value).toBe('admin.example.com');

    fireEvent.change(exclusions, { target: { value: ' admin.example.com:8443 \n\n10.0.0.5\n10.0.0.5' } });
    expect(onChange).toHaveBeenCalledWith({ exclusions: ['admin.example.com:8443', '10.0.0.5'] });

    fireEvent.change(exclusions, { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith({ exclusions: [] });

    rerenderValues({ ...base, exclusions: ['payroll', '10.0.0.9'] });
    expect(exclusions.value).toBe('payroll\n10.0.0.9');
  });

  it.each<SessionKind>(['code', 'mobile'])('hides Exclusions for %s sessions', (kind) => {
    renderForm({ ...base, kind });
    expect(screen.queryByLabelText(/^Exclusions/)).toBeNull();
  });

  it.each<SessionKind>(['general', 'network', 'osint'])('shows Exclusions for %s sessions', (kind) => {
    renderForm({ ...base, kind });
    expect(screen.getByLabelText(/^Exclusions/)).toBeInTheDocument();
  });

  it('includes field labels in the accessible names of server, proxy and VPN dropdowns', () => {
    renderForm(base);
    expect(screen.getByRole('button', { name: 'Execution server: Local (this host)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Egress proxy: Direct (no proxy)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'VPN: No VPN' })).toBeInTheDocument();
  });
});
