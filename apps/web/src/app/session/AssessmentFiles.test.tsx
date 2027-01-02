import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMockClient, type ApiClient, type FileMeta } from '@redcell/api-client';
import { useToasts } from '@/components/ui/toast';

const h = vi.hoisted(() => ({ client: null as unknown as ApiClient }));

vi.mock('@/lib/api', () => ({ useApi: () => h.client }));

import { AssessmentFiles } from './AssessmentFiles';

const fileMeta = (overrides: Partial<FileMeta>): FileMeta => ({
  id: 'f-1',
  sessionId: 'ses-1',
  filename: 'app.apk',
  kind: 'assessment',
  contentType: 'application/octet-stream',
  size: 128,
  visibility: 'private',
  source: 'operator',
  createdAt: '2026-12-01T00:00:00Z',
  ...overrides,
});

function renderFiles(sessionId = 'ses-1') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AssessmentFiles sessionId={sessionId} />
    </QueryClientProvider>,
  );
}

describe('AssessmentFiles', () => {
  beforeEach(() => {
    h.client = createMockClient();
    useToasts.setState({ toasts: [] });
  });

  it('lists only files of kind assessment', async () => {
    vi.spyOn(h.client.files, 'list').mockResolvedValue([
      fileMeta({ id: 'f-1', filename: 'target.apk', kind: 'assessment' }),
      fileMeta({ id: 'f-2', filename: 'note.png', kind: 'attachment' }),
      fileMeta({ id: 'f-3', filename: 'summary.pdf', kind: 'report' }),
    ]);

    renderFiles();

    expect(await screen.findByText('target.apk')).toBeInTheDocument();
    expect(screen.queryByText('note.png')).toBeNull();
    expect(screen.queryByText('summary.pdf')).toBeNull();
  });

  it('continues uploading the second file when the first fails with a reason', async () => {
    vi.spyOn(h.client.files, 'list').mockResolvedValue([]);
    const first = new File(['bad'], 'bad.exe', { type: 'application/octet-stream' });
    const second = new File(['ok'], 'good.apk', { type: 'application/octet-stream' });
    const uploadSpy = vi
      .spyOn(h.client.files, 'upload')
      .mockRejectedValueOnce(Object.assign(new Error('400 Bad Request'), { status: 400, detail: 'Unsupported format.' }))
      .mockResolvedValueOnce(fileMeta({ id: 'f-2', filename: 'good.apk' }));

    renderFiles('ses-1');
    const input = screen.getByLabelText('Add assessment files');
    fireEvent.change(input, { target: { files: [first, second] } });

    await waitFor(() => expect(uploadSpy).toHaveBeenCalledTimes(2));
    expect(uploadSpy).toHaveBeenNthCalledWith(1, 'ses-1', first, 'assessment');
    expect(uploadSpy).toHaveBeenNthCalledWith(2, 'ses-1', second, 'assessment');
    expect(useToasts.getState().toasts).toContainEqual(
      expect.objectContaining({ title: 'Unsupported format.', tone: 'error' }),
    );
    expect(useToasts.getState().toasts).toContainEqual(
      expect.objectContaining({ title: 'Added good.apk to the assessment files', tone: 'success' }),
    );
  });

  it('shows Could not upload with the file name when the error has no detail', async () => {
    vi.spyOn(h.client.files, 'list').mockResolvedValue([]);
    const file = new File(['data'], 'broken.apk', { type: 'application/octet-stream' });
    vi.spyOn(h.client.files, 'upload').mockRejectedValueOnce(new Error('network'));

    renderFiles('ses-1');
    fireEvent.change(screen.getByLabelText('Add assessment files'), { target: { files: [file] } });

    await waitFor(() =>
      expect(useToasts.getState().toasts).toContainEqual(
        expect.objectContaining({ title: 'Could not upload broken.apk', tone: 'error' }),
      ),
    );
  });

  it('asks before removing a file and deletes only after confirmation', async () => {
    vi.spyOn(h.client.files, 'list').mockResolvedValue([fileMeta({ id: 'f-9', filename: 'target.apk' })]);
    const removeSpy = vi.spyOn(h.client.files, 'remove').mockResolvedValue(undefined);

    renderFiles('ses-1');
    fireEvent.click(await screen.findByRole('button', { name: 'Remove' }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Remove file')).toBeInTheDocument();
    expect(removeSpy).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(removeSpy).toHaveBeenCalledWith('f-9'));
  });
});
