import { useCallback, useEffect, useRef, useState } from 'react';
import type { ChatAttachment } from '@redcell/api-client';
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

export function usePendingFiles(upload: (file: File) => Promise<ChatAttachment>) {
  const [files, setFiles] = useState<PendingFile[]>([]);
  const live = useRef<PendingFile[]>([]);
  const send = useRef(upload);

  useEffect(() => {
    send.current = upload;
  }, [upload]);

  useEffect(() => {
    live.current = files;
  }, [files]);

  useEffect(() => () => live.current.forEach((f) => dropPreview(f.preview)), []);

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
        .then((att) => setFiles((prev) => prev.map((f) => (f.id === pf.id ? { ...f, status: 'ready', att } : f))))
        .catch((err: unknown) =>
          setFiles((prev) =>
            prev.map((f) =>
              f.id === pf.id
                ? { ...f, status: 'error', error: errorDetail(err) ?? 'This file could not be attached.' }
                : f,
            ),
          ),
        );
    });
  }, []);

  const remove = useCallback((id: string) => {
    setFiles((prev) => {
      dropPreview(prev.find((f) => f.id === id)?.preview);
      return prev.filter((f) => f.id !== id);
    });
  }, []);

  const take = useCallback((): PendingFile[] => {
    const ready = files.filter((f) => f.status === 'ready' && f.att);
    if (ready.length) setFiles((prev) => prev.filter((f) => !ready.some((r) => r.id === f.id)));
    return ready;
  }, [files]);

  const restore = useCallback((ready: PendingFile[]) => {
    if (ready.length) setFiles((prev) => [...ready, ...prev]);
  }, []);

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
