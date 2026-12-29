import { describe, expect, it } from 'vitest';
import type { SessionSettingsValues } from '@redcell/api-client';
import { startBlocker } from './fields';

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
