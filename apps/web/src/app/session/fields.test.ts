import { describe, expect, it } from 'vitest';
import type { Session, SessionSettingsValues } from '@redcell/api-client';
import { APPLY_NOW, changedPatch, startBlocker, toUpdate, valuesOf } from './fields';

const base: SessionSettingsValues = {
  name: 'Shop',
  client: '',
  kind: 'network',
  source: '',
  scope: ['10.0.0.5'],
  targets: ['http://10.0.0.5:5000'],
  exclusions: [],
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

describe('startBlocker', () => {
  it('names what is missing before a run can start', () => {
    expect(startBlocker(base, false)).toBeNull();
    expect(startBlocker({ ...base, targets: [] }, false)).toBe('Add at least one target first.');
    expect(startBlocker({ ...base, scope: [] }, false)).toBe('Add at least one scope entry first.');
    expect(startBlocker({ ...base, kind: 'code', targets: [] }, false)).toBe('Add the repository URL or folder first.');
    expect(startBlocker({ ...base, kind: 'mobile', targets: [] }, true)).toBeNull();
    expect(startBlocker({ ...base, kind: 'mobile', targets: [] }, false)).toBe('Upload the app binary first.');
    expect(startBlocker({ ...base, kind: 'mobile', targets: [] }, null)).toBeNull();
    expect(startBlocker({ ...base, kind: 'osint', targets: [] }, null)).toBeNull();
  });
});

describe('exclusions helpers', () => {
  it('reads, diffs and maps exclusions including clearing to empty', () => {
    const session: Session = {
      id: 'ses-1',
      name: 'Shop',
      client: '',
      kind: 'network',
      scope: ['10.0.0.5'],
      targets: ['http://10.0.0.5:5000'],
      exclusions: ['admin.example.com'],
      status: 'active',
      createdAt: '2026-01-01T00:00:00Z',
      servers: [],
      noiseProfile: 'balanced',
      interceptionMode: 'autonomous',
      findingsCount: 0,
      severityCounts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    };
    const saved = valuesOf(session);
    expect(saved.exclusions).toEqual(['admin.example.com']);
    expect(changedPatch(saved, { ...saved })).toEqual({});

    const added = changedPatch(saved, { ...saved, exclusions: ['admin.example.com', '10.0.0.9'] });
    expect(added).toEqual({ exclusions: ['admin.example.com', '10.0.0.9'] });
    expect(toUpdate(added)).toEqual({ exclusions: ['admin.example.com', '10.0.0.9'] });

    const cleared = changedPatch(saved, { ...saved, exclusions: [] });
    expect(cleared).toEqual({ exclusions: [] });
    expect(toUpdate(cleared)).toEqual({ exclusions: [] });

    expect(APPLY_NOW).toContain('exclusions');
  });
});
