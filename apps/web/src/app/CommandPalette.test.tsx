import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const nav = vi.fn();
const acme = { id: 'ses-42', name: 'Acme External', client: 'Acme Corp', targets: ['acme.com'] };
let sessions = [acme];
vi.mock('react-router-dom', () => ({ useNavigate: () => nav }));
vi.mock('@/features/hooks', () => ({
  useSessions: () => ({ data: sessions }),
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

  it('tells screen readers which result is picked', () => {
    render(<CommandPalette open onClose={() => {}} />);
    const input = screen.getByRole('combobox', { name: 'Search' });
    const picked = () => screen.getByRole('option', { selected: true });
    expect(input).toHaveAttribute('aria-controls', screen.getByRole('listbox', { name: 'Results' }).id);
    expect(input).toHaveAttribute('aria-activedescendant', picked().id);
    expect(picked()).toHaveTextContent('New session');

    fireEvent.keyDown(input, { key: 'ArrowDown' });
    expect(picked()).toHaveTextContent('Overview');
    expect(input).toHaveAttribute('aria-activedescendant', picked().id);

    fireEvent.change(input, { target: { value: 'nothing like this' } });
    expect(input).toHaveAttribute('aria-expanded', 'false');
    expect(input).not.toHaveAttribute('aria-activedescendant');
  });

  it('keeps a result picked when the picked one goes away', () => {
    sessions = [acme, { ...acme, id: 'ses-43', name: 'Acme Internal' }];
    try {
      const { rerender } = render(<CommandPalette open onClose={() => {}} />);
      const input = screen.getByRole('combobox', { name: 'Search' });
      const picked = () => screen.getByRole('option', { selected: true });
      fireEvent.change(input, { target: { value: 'acme' } });
      fireEvent.keyDown(input, { key: 'ArrowDown' });
      expect(picked()).toHaveTextContent('Acme Internal');

      sessions = [acme];
      rerender(<CommandPalette open onClose={() => {}} />);
      expect(picked()).toHaveTextContent('Acme External');
      expect(input).toHaveAttribute('aria-activedescendant', picked().id);
    } finally {
      sessions = [acme];
    }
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
    expect(input).toHaveFocus();
    await user.tab();
    expect(input).toHaveFocus();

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
});
