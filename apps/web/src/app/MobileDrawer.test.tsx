import { readFileSync } from 'node:fs';
import path from 'node:path';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { MobileDrawer } from './MobileDrawer';

const mobileCss = readFileSync(path.resolve(import.meta.dirname, '../styles/mobile.css'), 'utf8');

function renderDrawer(props: Partial<Parameters<typeof MobileDrawer>[0]> = {}) {
  const base = {
    open: true,
    onClose: vi.fn(),
    onUpdate: vi.fn(),
    onToggleTheme: vi.fn(),
    onSignOut: vi.fn(),
  };
  const merged = { ...base, ...props };
  render(
    <MemoryRouter>
      <MobileDrawer {...merged} />
    </MemoryRouter>,
  );
  return merged;
}

describe('MobileDrawer', () => {
  it('renders nothing when closed', () => {
    renderDrawer({ open: false });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('shows the secondary destinations and actions when open', () => {
    renderDrawer();
    expect(screen.getByRole('link', { name: 'Servers' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Proxies' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Settings' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Updates' })).toHaveAttribute('href', '/updates');
    expect(screen.getByRole('button', { name: 'Toggle theme' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument();
  });

  it('links to the notifications page and shows how many are unread', () => {
    const { onClose } = renderDrawer({ unread: 3 });
    const link = screen.getByRole('link', { name: '3 unread notifications' });
    expect(link).toHaveAttribute('href', '/notifications');
    expect(link).toHaveTextContent('3');
    fireEvent.click(link);
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('shows no count when everything is read', () => {
    renderDrawer({ unread: 0 });
    expect(screen.getByRole('link', { name: 'Notifications' })).toBeInTheDocument();
  });

  it('shows the Update control only when an update is available', () => {
    const { onUpdate, onClose } = renderDrawer({
      version: { current: '0.3.8', latest: 'v0.4.0', updateAvailable: true },
    });
    const btn = screen.getByRole('button', { name: 'Update' });
    fireEvent.click(btn);
    expect(onUpdate).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('hides the Update control when up to date', () => {
    renderDrawer({ version: { current: '0.4.0', updateAvailable: false } });
    expect(screen.queryByRole('button', { name: 'Update' })).toBeNull();
  });

  it('closes on Escape', () => {
    const { onClose } = renderDrawer();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('lets the navigation list scroll while keeping header, footer, and items from shrinking', () => {
    const style = document.createElement('style');
    style.textContent = mobileCss;
    document.head.appendChild(style);
    try {
      renderDrawer();
      const drawer = screen.getByRole('dialog', { name: 'Menu' });
      const head = drawer.querySelector('.mdrawer-head') as HTMLElement;
      const nav = screen.getByRole('navigation', { name: 'Secondary' });
      const foot = drawer.querySelector('.mdrawer-foot') as HTMLElement;

      const drawerStyle = getComputedStyle(drawer);
      expect(drawerStyle.display).toBe('flex');
      expect(drawerStyle.flexDirection).toBe('column');
      expect(drawerStyle.height).toBe('100%');

      const navStyle = getComputedStyle(nav);
      expect(navStyle.flexGrow).toBe('1');
      expect(navStyle.minHeight).toBe('0px');
      expect(navStyle.overflowY).toBe('auto');

      expect(getComputedStyle(head).flexShrink).toBe('0');
      expect(getComputedStyle(foot).flexShrink).toBe('0');

      const items = drawer.querySelectorAll<HTMLElement>('.mdrawer-item');
      expect(items.length).toBeGreaterThanOrEqual(8);
      for (const item of items) {
        const itemStyle = getComputedStyle(item);
        expect(itemStyle.flexShrink).toBe('0');
        expect(itemStyle.minHeight).toBe('44px');
      }
    } finally {
      style.remove();
    }
  });

  it('traps Tab and Shift+Tab inside the drawer and returns focus to the opener on close', async () => {
    const user = userEvent.setup();
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <MemoryRouter>
          <button type="button" onClick={() => setOpen(true)}>
            Menu trigger
          </button>
          <MobileDrawer
            open={open}
            onClose={() => setOpen(false)}
            onUpdate={() => undefined}
            onToggleTheme={() => undefined}
            onSignOut={() => undefined}
          />
          <button type="button">Page behind</button>
        </MemoryRouter>
      );
    }

    render(<Harness />);
    const trigger = screen.getByRole('button', { name: 'Menu trigger' });
    await user.click(trigger);

    const drawer = screen.getByRole('dialog', { name: 'Menu' });
    expect(drawer).toHaveFocus();

    await user.tab({ shift: true });
    expect(screen.getByRole('button', { name: 'Sign out' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Page behind' })).not.toHaveFocus();

    await user.tab();
    const firstLink = drawer.querySelector('a[href]') as HTMLElement;
    expect(firstLink).toHaveFocus();

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Menu' })).toBeNull();
    expect(trigger).toHaveFocus();

    await user.click(trigger);
    const backdrop = screen.getByRole('dialog', { name: 'Menu' }).parentElement as HTMLElement;
    const mousedown = new MouseEvent('mousedown', { bubbles: true, cancelable: true });
    fireEvent(backdrop, mousedown);
    expect(mousedown.defaultPrevented).toBe(true);
    expect(screen.queryByRole('dialog', { name: 'Menu' })).toBeNull();
    expect(trigger).toHaveFocus();
  });
});
