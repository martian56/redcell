import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const nav = vi.fn();
vi.mock('react-router-dom', () => ({ useNavigate: () => nav }));
vi.mock('@/features/hooks', () => ({
  useSessions: () => ({ data: [{ id: 'ses-42', name: 'Acme External', client: 'Acme Corp', targets: ['acme.com'] }] }),
  useServers: () => ({ data: [{ id: 'srv-1', name: 'kali-eu', host: '10.0.0.5' }] }),
  useProxies: () => ({ data: [{ id: 'px-1', label: 'burp', url: 'http://127.0.0.1:8080' }] }),
  useVpnProfiles: () => ({
    data: [{ id: 'vpn-1', name: 'HTB EU', kind: 'openvpn', summary: { remoteHost: 'edge.hackthebox.eu' } }],
  }),
}));

import { CommandPalette } from './CommandPalette';

describe('CommandPalette', () => {
  it('shows pages by default and jumps to a matching session on Enter', () => {
    render(<CommandPalette open onClose={() => {}} />);
    expect(screen.getByText('Overview')).toBeTruthy();
    expect(screen.queryByText('Acme External')).toBeNull();

    const input = screen.getByPlaceholderText(/search sessions/i);
    fireEvent.change(input, { target: { value: 'acme' } });
    expect(screen.getByText('Acme External')).toBeTruthy();

    fireEvent.keyDown(input, { key: 'Enter' });
    expect(nav).toHaveBeenCalledWith('/sessions/ses-42');
  });

  it('opens the notifications page', () => {
    render(<CommandPalette open onClose={() => {}} />);
    const input = screen.getByPlaceholderText(/search sessions/i);
    fireEvent.change(input, { target: { value: 'notif' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(nav).toHaveBeenCalledWith('/notifications');
  });

  it('finds a server by its host and a proxy by its url', () => {
    render(<CommandPalette open onClose={() => {}} />);
    const input = screen.getByPlaceholderText(/search sessions/i);
    fireEvent.change(input, { target: { value: '10.0.0.5' } });
    expect(screen.getByText('kali-eu')).toBeTruthy();
    fireEvent.change(input, { target: { value: '8080' } });
    expect(screen.getByText('burp')).toBeTruthy();
  });

  it('scrolls the highlighted item into view with the arrow keys', () => {
    const original = Element.prototype.scrollIntoView;
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    try {
      render(<CommandPalette open onClose={() => {}} />);
      const input = screen.getByPlaceholderText(/search sessions/i);
      scrollIntoView.mockClear();

      fireEvent.keyDown(input, { key: 'ArrowDown' });
      const second = screen.getByRole('option', { name: /Overview/ });
      expect(second).toHaveClass('act');
      expect(scrollIntoView).toHaveBeenCalledTimes(1);
      expect(scrollIntoView.mock.contexts[0]).toBe(second);

      scrollIntoView.mockClear();
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      const last = screen.getByRole('option', { name: /Updates/ });
      expect(last).toHaveClass('act');
      expect(scrollIntoView).toHaveBeenCalledTimes(2);
      expect(scrollIntoView.mock.contexts[1]).toBe(last);
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it('traps Tab and Shift+Tab inside the palette and returns focus to the opener on close', async () => {
    const user = userEvent.setup();
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            Search trigger
          </button>
          <CommandPalette open={open} onClose={() => setOpen(false)} />
          <button type="button">Page behind</button>
        </>
      );
    }

    render(<Harness />);
    const trigger = screen.getByRole('button', { name: 'Search trigger' });
    await user.click(trigger);

    const input = screen.getByPlaceholderText(/search sessions/i);
    expect(input).toHaveFocus();

    await user.tab({ shift: true });
    const paletteButtons = screen.getByRole('dialog', { name: 'Command palette' }).querySelectorAll('button');
    expect(paletteButtons[paletteButtons.length - 1]).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Page behind' })).not.toHaveFocus();

    await user.tab();
    expect(input).toHaveFocus();

    await user.tab();
    expect(paletteButtons[0]).toHaveFocus();

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Command palette' })).toBeNull();
    expect(trigger).toHaveFocus();

    await user.click(trigger);
    const backdrop = screen.getByRole('dialog', { name: 'Command palette' }).parentElement as HTMLElement;
    const mousedown = new MouseEvent('mousedown', { bubbles: true, cancelable: true });
    fireEvent(backdrop, mousedown);
    expect(mousedown.defaultPrevented).toBe(true);
    expect(screen.queryByRole('dialog', { name: 'Command palette' })).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it('exposes combobox, listbox, option, and aria-activedescendant semantics', () => {
    render(<CommandPalette open onClose={() => {}} />);
    const input = screen.getByRole('combobox', { name: /search sessions/i });
    const listbox = screen.getByRole('listbox', { name: 'Search results' });
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(input).toHaveAttribute('aria-controls', listbox.id);

    const options = screen.getAllByRole('option');
    expect(options[0]).toHaveAttribute('aria-selected', 'true');
    expect(options[1]).toHaveAttribute('aria-selected', 'false');
    expect(input).toHaveAttribute('aria-activedescendant', options[0]!.id);

    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(options[0]).toHaveAttribute('aria-selected', 'false');
    expect(options[1]).toHaveAttribute('aria-selected', 'true');
    expect(input).toHaveAttribute('aria-activedescendant', options[1]!.id);

    fireEvent.change(input, { target: { value: 'zzzz-no-match' } });
    expect(input).toHaveAttribute('aria-expanded', 'false');
    expect(input).not.toHaveAttribute('aria-activedescendant');
  });
});
