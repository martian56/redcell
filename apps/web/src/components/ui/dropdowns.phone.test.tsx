import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { Combobox } from './Combobox';
import { Dropdown } from './Dropdown';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/mobile.css'), 'utf8');
const tokensCss = readFileSync(path.resolve(import.meta.dirname, '../../styles/tokens.css'), 'utf8');

describe('Dropdown and Combobox on a phone', () => {
  it('defines the phone variant under .rc-phone and a 44 px minimum tap size', () => {
    expect(tokensCss).toContain('@custom-variant phone (&:where(.rc-phone *));');
    expect(mobileCss).toContain('--rc-tap-min: 44px;');
  });

  it('gives Dropdown options a 44 px minimum height on phones while keeping scrolling and desktop sizing', () => {
    render(
      <Dropdown
        value="verified"
        options={[
          { value: 'candidate', label: 'Candidate' },
          { value: 'verified', label: 'Verified' },
          { value: 'dismissed', label: 'Dismissed' },
        ]}
        onChange={() => undefined}
        trigger={<span>Set status</span>}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Set status' }));
    const listbox = screen.getByRole('listbox');
    expect(listbox).toHaveClass('overflow-auto');

    for (const option of within(listbox).getAllByRole('button')) {
      expect(option).toHaveClass('px-2.5', 'py-1.5', 'text-xs', 'phone:min-h-[var(--rc-tap-min)]');
    }
  });

  it('gives Combobox rows and pagination arrows 44 px phone tap targets while keeping scrolling and desktop sizing', () => {
    const items = ['m1', 'm2', 'm3', 'm4', 'm5', 'm6', 'm7', 'm8'];
    render(
      <Combobox
        items={items}
        current="m1"
        getKey={(m) => m}
        getLabel={(m) => m}
        getMeta={(m) => `${m} meta`}
        custom={{ items: (text) => (items.includes(text.trim()) ? [] : [text.trim()]), note: () => 'Not listed.' }}
        onSelect={() => undefined}
        trigger={<span>Pick model</span>}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Pick model' }));
    const popover = document.querySelector('[data-popover]') as HTMLElement;
    const list = popover.querySelector('.max-h-64') as HTMLElement;
    expect(list).toHaveClass('overflow-auto');

    const rows = within(list).getAllByRole('button');
    expect(rows).toHaveLength(6);
    for (const row of rows) {
      expect(row).toHaveClass('px-2.5', 'py-1.5', 'phone:min-h-[var(--rc-tap-min)]', 'phone:justify-center');
    }

    const pager = popover.querySelector('.border-t') as HTMLElement;
    const arrows = within(pager).getAllByRole('button');
    expect(arrows).toHaveLength(2);
    for (const arrow of arrows) {
      expect(arrow).toHaveClass(
        'h-6',
        'w-6',
        'phone:min-h-[var(--rc-tap-min)]',
        'phone:min-w-[var(--rc-tap-min)]',
      );
    }

    fireEvent.change(screen.getByPlaceholderText('Search…'), { target: { value: 'custom-model' } });
    const typedRow = screen.getByRole('button', { name: /Use "custom-model"/ });
    expect(typedRow).toHaveClass('px-2.5', 'py-1.5', 'phone:min-h-[var(--rc-tap-min)]', 'phone:justify-center');
  });
});
