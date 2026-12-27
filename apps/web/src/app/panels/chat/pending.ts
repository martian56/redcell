import { useCallback, useEffect, useRef, useState } from 'react';
import { create } from 'zustand';
import type { ChatAttachment } from '@redcell/api-client';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';

export interface PendingFile {
  file: File;
  id: string;
  status: 'uploading' | 'ready' | 'error';
  att?: ChatAttachment;
  error?: string;
  preview?: string;
}

let seq = 0;
const abandoned = new Set<string>();

export function localPreview(file: File): string | undefined {
  if (!file.type.startsWith('image/')) return undefined;
  try {
    return URL.createObjectURL(file);
  } catch {
    return undefined;
  }
}

export function dropPreview(url: string | undefined): void {
  if (!url) return;
  try {
    URL.revokeObjectURL(url);
  } catch {
    return;
  }
}

type Upload = (file: File) => Promise<ChatAttachment>;
type Discard = (fileId: string) => Promise<unknown>;
type SetFiles = (change: (files: PendingFile[]) => PendingFile[]) => void;

const NO_FILES: PendingFile[] = [];

export const useDraftFiles = create<{ files: Record<string, PendingFile[]> }>()(() => ({ files: {} }));

export function forgetDraftFiles(draftKey: string): void {
  const { [draftKey]: dropped, ...files } = useDraftFiles.getState().files;
  dropped?.forEach((f) => dropPreview(f.preview));
  useDraftFiles.setState({ files });
}

export function useDraftPendingFiles(draftKey: string, upload: Upload, discard: Discard) {
  const files = useDraftFiles((s) => s.files[draftKey] ?? NO_FILES);
  const setFiles = useCallback<SetFiles>(
    (change) =>
      useDraftFiles.setState((s) => {
        const next = { ...s.files };
        const changed = change(next[draftKey] ?? NO_FILES);
        if (changed.length) next[draftKey] = changed;
        else delete next[draftKey];
        return { files: next };
      }),
    [draftKey],
  );
  return usePendingList(files, setFiles, upload, discard);
}

export function usePendingFiles(upload: Upload, discard: Discard) {
  const [files, setFiles] = useState<PendingFile[]>([]);
  const live = useRef<PendingFile[]>([]);

  useEffect(() => {
    live.current = files;
  }, [files]);

  useEffect(() => () => live.current.forEach((f) => dropPreview(f.preview)), []);

  return usePendingList(files, setFiles, upload, discard);
}

function usePendingList(files: PendingFile[], setFiles: SetFiles, upload: Upload, discard: Discard) {
  const send = useRef(upload);
  const drop = useRef(discard);

  useEffect(() => {
    send.current = upload;
    drop.current = discard;
  }, [upload, discard]);

  const forget = useCallback((att: ChatAttachment) => {
    void (async () => drop.current(att.fileId))().catch((err: unknown) =>
      toast(errorDetail(err) ?? `${att.filename} could not be deleted.`, 'error'),
    );
  }, []);

  const add = useCallback((incoming: File[]) => {
    if (!incoming.length) return;
    const added: PendingFile[] = incoming.map((file) => ({
      file,
      id: `pf-${++seq}`,
      status: 'uploading',
      preview: localPreview(file),
    }));
    setFiles((prev) => [...prev, ...added]);
    added.forEach((pf) => {
      send.current(pf.file)
        .then((att) => {
          if (abandoned.delete(pf.id)) forget(att);
          else setFiles((prev) => prev.map((f) => (f.id === pf.id ? { ...f, status: 'ready', att } : f)));
        })
        .catch((err: unknown) => {
          if (abandoned.delete(pf.id)) return;
          setFiles((prev) =>
            prev.map((f) =>
              f.id === pf.id
                ? { ...f, status: 'error', error: errorDetail(err) ?? 'This file could not be attached.' }
                : f,
            ),
          );
        });
    });
  }, [setFiles, forget]);

  const remove = useCallback((id: string) => {
    const gone = files.find((f) => f.id === id);
    if (!gone) return;
    dropPreview(gone.preview);
    if (gone.att) forget(gone.att);
    else if (gone.status === 'uploading') abandoned.add(id);
    setFiles((prev) => prev.filter((f) => f.id !== id));
  }, [files, setFiles, forget]);

  const take = useCallback((): PendingFile[] => {
    const ready = files.filter((f) => f.status === 'ready' && f.att);
    if (ready.length) setFiles((prev) => prev.filter((f) => !ready.some((r) => r.id === f.id)));
    return ready;
  }, [files, setFiles]);

  const restore = useCallback((ready: PendingFile[]) => {
    if (ready.length) setFiles((prev) => [...ready, ...prev]);
  }, [setFiles]);

  const settle = useCallback((ready: PendingFile[]) => {
    ready.forEach((f) => dropPreview(f.preview));
  }, []);

  return {
    files,
    add,
    remove,
    take,
    restore,
    settle,
    uploading: files.some((f) => f.status === 'uploading'),
    ready: files.some((f) => f.status === 'ready'),
  };
}
