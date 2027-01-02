import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import type { Finding, Host } from '@redcell/api-client';

const LONG_LOCATION =
  'https://app.example.test/api/v2/tenants/default/reports/exports/download?token=abcdefghijklmnopqrstuvwxyz01234567890123456789';

const host: Host = {
  id: 'host-1',
  sessionId: 'ses-1',
  host: 'app.example.test',
  ip: '10.0.0.10',
  source: 'nmap',
  ports: [],
  tech: [],
};

const finding: Finding = {
  id: 'f-1',
  sessionId: 'ses-1',
  title: 'Reflected XSS',
  severity: 'high',
  cvss: 7.4,
  location: LONG_LOCATION,
  status: 'accepted_risk',
  createdAt: '2026-12-01T00:00:00Z',
};

vi.mock('@/features/hooks', () => ({
  useFindings: () => ({ data: [finding] }),
  useLoot: () => ({ data: [] }),
  useCoverageHosts: () => ({ data: [] }),
}));

import { HostDetail } from './HostDetail';

describe('HostDetail', () => {
  it('constrains the finding location cell so long URLs truncate and Status stays visible', () => {
    render(<HostDetail host={host} sessionId="ses-1" onBack={vi.fn()} />);
    const table = screen.getByRole('table', { name: 'Findings on this host' });
    const locationEl = within(table).getByText(LONG_LOCATION);
    expect(locationEl).toHaveClass('truncate');
    const findingCell = locationEl.closest('td');
    expect(findingCell).toHaveClass('w-full', 'max-w-0');
    const statusCell = within(table).getByText('Accepted Risk').closest('td');
    expect(statusCell).toHaveClass('whitespace-nowrap');
  });
});
