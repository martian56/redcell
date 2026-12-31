import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import type { Settings } from '@redcell/api-client';
import { ContextLimits } from './ContextLimits';

const execution = (extra: Partial<Settings['execution']> = {}) => ({
  backend: 'local-docker', dockerImage: 'k', mobileDockerImage: 'm', learnFromRuns: true, ...extra,
}) as Settings['execution'];

describe('context settings', () => {
  it('starts from the defaults when nothing was saved', () => {
    render(<ContextLimits value={execution()} onChange={vi.fn()} />);
    expect(screen.getByRole('switch', { name: 'Compact the context automatically' })).toBeChecked();
    expect(screen.getByRole('group', { name: 'Compact at' })).toHaveTextContent('80%');
    expect(screen.getByRole('group', { name: 'Token limit for one sub-agent' })).toHaveTextContent('No limit');
  });

  it('saves the chosen values and keeps an unusual one on the list', () => {
    const onChange = vi.fn();
    render(<ContextLimits value={execution({ compactAtPercent: 73 })} onChange={onChange} />);
    const percent = screen.getByRole('group', { name: 'Compact at' });
    fireEvent.click(within(percent).getByRole('button', { name: '73%' }));
    fireEvent.click(within(screen.getByRole('listbox')).getByRole('option', { name: '60%' }));
    const cap = screen.getByRole('group', { name: 'Token limit for one sub-agent' });
    fireEvent.click(within(cap).getByRole('button'));
    fireEvent.click(within(screen.getByRole('listbox')).getByRole('option', { name: '1.0M' }));
    expect(onChange.mock.calls).toEqual([[{ compactAtPercent: 60 }], [{ agentTokenCap: 1_000_000 }]]);
  });

  it('turns the threshold off together with automatic compaction', () => {
    render(<ContextLimits value={execution({ autoCompact: false })} onChange={vi.fn()} />);
    expect(within(screen.getByRole('group', { name: 'Compact at' })).getByRole('button')).toBeDisabled();
  });
});
