import { useRef } from 'react';
import { useConfirm } from '@/components/ui/ConfirmDialog';
import { useDeleteFile, useFiles, useUploadFile } from '@/features/hooks';
import { errorDetail } from '@/lib/errors';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';

export function useAssessmentUpload(sessionId: string) {
  const upload = useUploadFile(sessionId);
  return async (files: File[]) => {
    for (const file of files) {
      try {
        await upload.mutateAsync({ file, kind: 'assessment' });
        toast(`Added ${file.name} to the assessment files`, 'success');
      } catch (err) {
        toast(errorDetail(err) ?? `Could not upload ${file.name}`, 'error');
      }
    }
  };
}

export function AssessmentFiles({ sessionId }: { sessionId: string }) {
  const { data } = useFiles(sessionId);
  const remove = useDeleteFile(sessionId);
  const add = useAssessmentUpload(sessionId);
  const [confirm, confirmDialog] = useConfirm();
  const fileRef = useRef<HTMLInputElement>(null);
  const files = (data ?? []).filter((f) => f.kind === 'assessment');
  return (
    <div className="field">
      {confirmDialog}
      <span className="label">
        Assessment files <span className="opt">(staged at /root/assessment)</span>
      </span>
      <div style={{ display: 'grid', gap: 6 }}>
        {files.map((f) => (
          <div key={f.id} className="formrow" style={{ padding: '8px 0' }}>
            <span className="mono meta">{f.filename}</span>
            <button
              type="button"
              className="btn sm ghost"
              onClick={() =>
                confirm({
                  title: 'Remove file',
                  body: `Remove "${f.filename}"? This cannot be undone.`,
                  action: 'Remove',
                  run: () => remove.mutate(f.id),
                })
              }
            >
              Remove
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn ghost"
          style={{ borderStyle: 'dashed', borderColor: 'var(--line)', justifyContent: 'center' }}
          onClick={() => fileRef.current?.click()}
        >
          <Icon name="plus" />
          Add files
        </button>
        <input
          ref={fileRef}
          type="file"
          multiple
          aria-label="Add assessment files"
          style={{ display: 'none' }}
          onChange={(e) => {
            const picked = Array.from(e.target.files ?? []);
            if (picked.length) void add(picked);
            e.target.value = '';
          }}
        />
      </div>
    </div>
  );
}
