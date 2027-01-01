import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

const h = vi.hoisted(() => ({
  login: vi.fn(async () => ({})),
}));

vi.mock('@/lib/api', () => ({
  useApi: () => ({
    auth: {
      firstRun: vi.fn(async () => ({ adminPasswordHint: undefined })),
      me: vi.fn(async () => ({})),
      login: h.login,
    },
  }),
}));

import { AuthGate } from './AuthGate';
import { useSession } from '@/store/session';

describe('AuthGate login screen', () => {
  it('does not disclose a version or a bind notice before auth', async () => {
    useSession.setState({ authed: false });
    render(
      <AuthGate>
        <div>secret dashboard</div>
      </AuthGate>,
    );
    await screen.findByRole('button', { name: /sign in/i });
    const text = document.body.textContent ?? '';
    expect(screen.getByLabelText('Username')).toBeTruthy();
    expect(text).not.toMatch(/v\d+\.\d+/);
    expect(text).not.toContain('127.0.0.1');
    expect(screen.queryByText(/secret dashboard/i)).toBeNull();
  });

  it('keeps an accessible name and marks aria-busy while signing in', async () => {
    let finishLogin: () => void = () => {};
    h.login.mockImplementationOnce(
      () => new Promise((resolve) => {
        finishLogin = () => resolve({});
      }),
    );
    useSession.setState({ authed: false });
    render(
      <AuthGate>
        <div>secret dashboard</div>
      </AuthGate>,
    );
    const submit = await screen.findByRole('button', { name: 'Sign in' });
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'admin' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret' } });
    fireEvent.click(submit);

    const busyBtn = await screen.findByRole('button', { name: 'Signing in' });
    expect(busyBtn).toBeDisabled();
    expect(busyBtn).toHaveAttribute('aria-busy', 'true');

    finishLogin();
    expect(await screen.findByText('secret dashboard')).toBeInTheDocument();
  });
});
