import { beforeEach, describe, expect, it } from 'vitest';
import { useShells } from './shells';

beforeEach(() => useShells.setState({ active: {} }));

describe('useShells', () => {
  it('tracks the active terminal tab of each session', () => {
    expect(useShells.getState().active).toEqual({});
    useShells.getState().setActive('ses-1', 'sh-1');
    useShells.getState().setActive('ses-2', 'sh-2');
    expect(useShells.getState().active).toEqual({ 'ses-1': 'sh-1', 'ses-2': 'sh-2' });
  });
});
