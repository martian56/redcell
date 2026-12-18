import { useCallback, useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/cn';
import { useUI } from '@/store/ui';
import { useChat } from '@/features/hooks';
import { useApi } from '@/lib/api';
import { Button, Empty } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';
import { Markdown } from '@/components/ui/Markdown';
import { Thinking } from '@/components/ui/Thinking';
import type { ChatAttachment } from '@redcell/api-client';

interface PendingFile {
  file: File;
  id: string;
}

let fileSeq = 0;

function formatBytes(n: number): string {
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / 1024 ** i).toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function isImageType(ct: string | undefined): boolean {
  return !!ct && ct.startsWith('image/');
}

export function ChatPanel() {
  const runId = useUI((s) => s.activeRunId);
  const sessionId = useUI((s) => s.activeSessionId);
  const { messages, send } = useChat(runId);
  const api = useApi();
  const [text, setText] = useState('');
  const [pending, setPending] = useState(false);
  const [priority, setPriority] = useState(false);
  const [files, setFiles] = useState<PendingFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  }, [messages.length, pending]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`;
  }, [text]);

  useEffect(() => {
    const last = messages[messages.length - 1];
    if (last && last.role === 'assistant') setPending(false);
  }, [messages]);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => setPending(false), 120000);
    return () => clearTimeout(t);
  }, [pending]);

  const addFiles = useCallback((incoming: File[]) => {
    setFiles((prev) => [
      ...prev,
      ...incoming.map((file) => ({ file, id: `pf-${++fileSeq}` })),
    ]);
  }, []);

  const removeFile = useCallback((id: string) => {
    setFiles((prev) => prev.filter((f) => f.id !== id));
  }, []);

  const onDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(true);
  }, []);

  const onDragLeave = useCallback(() => {
    setDragOver(false);
  }, []);

  const onDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      const dropped = Array.from(e.dataTransfer.files);
      if (dropped.length) addFiles(dropped);
    },
    [addFiles],
  );

  if (!runId) return <Empty>No active run.</Empty>;

  const submit = async (value?: string) => {
    const t = (value ?? text).trim();
    if (!t && !files.length) return;
    if (value === undefined) setText('');

    let attachments: ChatAttachment[] | undefined;
    if (files.length && sessionId) {
      setUploading(true);
      const uploaded: ChatAttachment[] = [];
      for (const pf of files) {
        try {
          const meta = await api.files.upload(sessionId, pf.file, 'chat');
          uploaded.push({
            fileId: meta.id,
            filename: meta.filename,
            contentType: meta.contentType,
            size: meta.size,
          });
        } catch {
          // skip failed uploads
        }
      }
      setUploading(false);
      setFiles([]);
      if (uploaded.length) attachments = uploaded;
    }

    setPending(true);
    void send(t, {
      ...(attachments ? { attachments } : {}),
      ...(priority ? { priority: true } : {}),
    });
    setPriority(false);
  };

  const answeredBefore = (idx: number) => messages.slice(idx + 1).some((m) => m.role === 'operator');

  return (
    <div
      className="flex h-full flex-col"
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      <div
        ref={scroller}
        className={cn(
          'flex min-h-0 flex-1 flex-col gap-2.5 overflow-auto p-3',
          dragOver && 'ring-2 ring-inset ring-accent/40',
        )}
      >
        {messages.length === 0 && !pending ? (
          <Empty>Steer the run. Tell the orchestrator to focus, exploit, escalate, or explain.</Empty>
        ) : (
          messages.map((m, i) => {
            const isQuestion = m.role === 'assistant' && !!m.options?.length;
            const answered = isQuestion && answeredBefore(i);
            const isPriority = m.role === 'operator' && m.priority;
            return (
              <div
                key={m.id}
                className={cn(
                  'msg-in max-w-[85%] rounded-[var(--radius)] px-3 py-2 text-xs leading-relaxed',
                  m.role === 'operator'
                    ? isPriority
                      ? 'self-end border border-orange-500/60 bg-orange-500/10 text-accent-ink'
                      : 'self-end bg-accent-dim text-accent-ink'
                    : cn('self-start border bg-panel2 text-text', isQuestion ? 'border-accent' : 'border-border'),
                )}
              >
                {isPriority ? (
                  <div className="mb-1 font-mono text-[9px] font-bold uppercase tracking-wider text-orange-400">
                    Priority
                  </div>
                ) : null}
                {isQuestion ? (
                  <div className="mb-1 font-mono text-[9px] font-bold uppercase tracking-wider text-accent">
                    Agent asks
                  </div>
                ) : null}
                {m.role === 'operator' ? m.text : <Markdown>{m.text}</Markdown>}
                {m.attachments?.length ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {m.attachments.map((att) => (
                      <a
                        key={att.fileId}
                        href={api.files.downloadUrl(att.fileId)}
                        className="flex items-center gap-1.5 rounded border border-border bg-panel px-2 py-1 font-mono text-[10px] text-muted hover:text-text"
                      >
                        {isImageType(att.contentType) ? (
                          <img
                            src={api.files.downloadUrl(att.fileId)}
                            alt={att.filename}
                            className="h-8 w-8 rounded object-cover"
                          />
                        ) : (
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-3 w-3 flex-none opacity-50">
                            <path d="M9 1H4a1 1 0 0 0-1 1v12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V5L9 1z" />
                            <path d="M9 1v4h4" />
                          </svg>
                        )}
                        <span className="max-w-[120px] truncate">{att.filename}</span>
                        <span className="text-faint">{formatBytes(att.size)}</span>
                      </a>
                    ))}
                  </div>
                ) : null}
                {m.options?.length ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {m.options.map((opt) => (
                      <button type="button"
                        key={opt}
                        disabled={answered}
                        onClick={() => void submit(opt)}
                        className={cn(
                          'rounded-[var(--radius)] border px-2.5 py-1 text-[11px] font-semibold',
                          answered
                            ? 'cursor-default border-border bg-panel text-faint'
                            : 'border-border2 bg-panel text-muted hover:bg-elev hover:text-text',
                        )}
                      >
                        {opt}
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })
        )}
        {pending ? <Thinking /> : null}
      </div>

      {files.length > 0 ? (
        <div className="flex flex-wrap gap-1.5 border-t border-border bg-bg2 px-2 pt-2">
          {files.map((pf) => (
            <div
              key={pf.id}
              className="flex items-center gap-1 rounded border border-border bg-panel px-2 py-0.5 font-mono text-[10px] text-muted"
            >
              <span className="max-w-[140px] truncate">{pf.file.name}</span>
              <span className="text-faint">{formatBytes(pf.file.size)}</span>
              <button
                type="button"
                className="ml-0.5 text-faint hover:text-text"
                onClick={() => removeFile(pf.id)}
              >
                <Icon name="close" size={10} />
              </button>
            </div>
          ))}
        </div>
      ) : null}

      <div className="flex flex-none items-center gap-2 border-t border-border bg-bg2 p-2">
        <input
          ref={fileRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => {
            const picked = Array.from(e.target.files ?? []);
            if (picked.length) addFiles(picked);
            if (fileRef.current) fileRef.current.value = '';
          }}
        />
        <button
          type="button"
          className="flex h-9 w-9 flex-none items-center justify-center rounded-[var(--radius)] border border-border2 bg-bg text-faint transition-colors hover:text-text"
          onClick={() => fileRef.current?.click()}
          data-tip="Attach file"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-4 w-4" strokeWidth="1.5">
            <path d="M14 8.5l-5.5 5.5a3.5 3.5 0 0 1-5-5l6-6a2.5 2.5 0 0 1 3.5 3.5l-5.5 5.5a1 1 0 0 1-1.5-1.5L11 5.5" />
          </svg>
        </button>
        <textarea
          ref={inputRef}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void submit(); }
          }}
          rows={1}
          placeholder="Tell the orchestrator what to do..."
          className="min-h-9 max-h-[120px] flex-1 resize-none rounded-[var(--radius)] border border-border2 bg-bg px-3 py-2 text-[13px] text-text outline-none transition-colors placeholder:text-faint focus:border-accent"
        />
        <button
          type="button"
          onClick={() => setPriority((p) => !p)}
          className={cn(
            'flex h-9 w-9 flex-none items-center justify-center rounded-[var(--radius)] border text-sm font-bold transition-colors',
            priority
              ? 'border-orange-500/60 bg-orange-500/15 text-orange-400'
              : 'border-border2 bg-bg text-faint hover:text-text',
          )}
          data-tip="Priority message"
        >
          !
        </button>
        <Button
          variant="primary"
          onClick={() => void submit()}
          disabled={(!text.trim() && !files.length) || uploading}
        >
          <Icon name="steer" size={14} />
          {uploading ? 'Uploading...' : 'Send'}
        </Button>
      </div>
    </div>
  );
}
