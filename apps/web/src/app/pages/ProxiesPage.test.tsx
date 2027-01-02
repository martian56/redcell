import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { createMockClient, type ApiClient } from '@redcell/api-client';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient, toast: vi.fn() }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));
vi.mock('@/components/ui/toast', () => ({ toast: h.toast }));

import { ProxiesPage } from './ProxiesPage';

function openForm() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ProxiesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Add proxy' }));
  return within(screen.getByRole('dialog', { name: 'Add proxy' }));
}

type Form = ReturnType<typeof openForm>;

const type = (form: Form, label: string, value: string) =>
  fireEvent.change(form.getByLabelText(label), { target: { value } });
const click = (form: Form, name: string) => fireEvent.click(form.getByRole('button', { name }));

const spyOnCreate = () => vi.spyOn(h.client.proxies, 'create');

describe('add proxy form', () => {
  let create: ReturnType<typeof spyOnCreate>;
  beforeEach(() => {
    h.client = createMockClient();
    h.toast.mockReset();
    create = spyOnCreate();
  });

  it.each([
    ['label', '   ', 'http://10.0.0.5:8080', 'Give the proxy a label.'],
    ['URL', 'lab', '   ', 'Enter the URL of the proxy.'],
  ])('sends nothing without a %s', (_field, label, url, message) => {
    const form = openForm();
    type(form, 'Label', label);
    type(form, 'URL', url);
    click(form, 'Add');
    expect(form.getByText(message)).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it('sends the label and URL without spaces at their ends, then closes', async () => {
    const form = openForm();
    type(form, 'Label', '  lab  ');
    type(form, 'URL', ' http://10.0.0.5:8080 ');
    click(form, 'Add');
    await waitFor(() => expect(h.toast).toHaveBeenCalledWith('Proxy added', 'success'));
    expect(create).toHaveBeenCalledTimes(1);
    expect(create.mock.calls[0]![0]).toEqual({
      label: 'lab', url: 'http://10.0.0.5:8080', kind: 'http', auth: 'open', username: undefined, password: undefined,
    });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('sends the username and password when credentials are chosen', async () => {
    const form = openForm();
    type(form, 'Label', 'lab');
    type(form, 'URL', 'http://10.0.0.5:8080');
    click(form, 'Credentials');
    type(form, 'Username', 'operator');
    type(form, 'Password', 'example');
    click(form, 'Add');
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create.mock.calls[0]![0]).toMatchObject({ auth: 'credentials', username: 'operator', password: 'example' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('sends no username or password after going back to Open', async () => {
    const form = openForm();
    type(form, 'Label', 'lab');
    type(form, 'URL', 'http://10.0.0.5:8080');
    click(form, 'Credentials');
    type(form, 'Username', 'operator');
    type(form, 'Password', 'example');
    fireEvent.click(form.getByText('Open'));
    click(form, 'Add');
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    expect(create.mock.calls[0]![0]).toMatchObject({ auth: 'open', username: undefined, password: undefined });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});
