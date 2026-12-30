import { expect, it } from 'vitest';
import { changedFields } from './changedFields';

it('returns only the listed fields that changed, trimmed', () => {
  const before = { name: 'vps', host: 'bad host', region: 'eu', password: '' };
  const after = { name: ' vps-2 ', host: 'bad host ', region: '', password: 'x' };
  expect(changedFields(before, after, ['name', 'host', 'region'])).toEqual({ name: 'vps-2', region: '' });
});
