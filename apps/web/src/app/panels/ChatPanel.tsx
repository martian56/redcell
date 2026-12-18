import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { cn } from '@/lib/cn';
import { useUI } from '@/store/ui';
import { useChat, useRunEvents } from '@/features/hooks';
import { useApi } from '@/lib/api';
import { Empty } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';
import { Markdown } from '@/components/ui/Markdown';
import { Thinking } from '@/components/ui/Thinking';
import type { ChatAttachment, EventMsg } from '@redcell/api-client';

interface PendingFile {
  file: File;
  id: string;
}

let fileSeq = 0;

const STATUS_LABELS: Partial<Record<EventMsg['type'], string>> = {
  thought: 'Thinking',
  tool: 'Running',
  net: 'Probing',
  finding: 'Logging a finding',
  error: 'Recovering',
};

export function liveStatus(events: EventMsg[], since: number): { label: string; detail?: string } {
  let best: { label: string; detail?: string } | undefined;
  let bestTs = -Infinity;
  for (const e of events) {
    const label = STATUS_LABELS[e.type];
    if (!label) continue;
    const ts = Date.parse(e.ts);
    if (ts < since || ts <= bestTs) continue;
    const detail = e.text.replace(/\s+/g, ' ').trim();
    best = { label, detail: detail || undefined };
    bestTs = ts;
  }
  return best ?? { label: 'Thinking' };
}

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
  const events = useRunEvents(runId, 12);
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

  const lastOperatorTs = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i];
      if (m && m.role === 'operator') return Date.parse(m.ts);
    }
    return Number.POSITIVE_INFINITY;
  }, [messages]);

  const status = useMemo(
    () => (pending ? liveStatus(events, lastOperatorTs) : null),
    [pending, events, lastOperatorTs],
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
          'flex min-h-0 flex-1 flex-col gap-4 overflow-auto p-4',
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
              <div key={m.id} className="msg-in flex flex-col gap-1.5">
                <div className="flex items-center gap-2">
                  <span
                    className={cn(
                      'font-mono text-[10px] font-bold uppercase tracking-wider',
                      m.role === 'operator' ? 'text-accent' : 'text-info',
                    )}
                  >
                    {m.role === 'operator' ? 'You' : 'Orchestrator'}
                  </span>
                  {isPriority ? (
                    <span className="rounded-sm bg-orange-500/15 px-1.5 py-px font-mono text-[9px] font-bold uppercase tracking-wider text-orange-400">
                      Priority
                    </span>
                  ) : null}
                  {isQuestion && !answered ? (
                    <span className="rounded-sm bg-accent/15 px-1.5 py-px font-mono text-[9px] font-bold uppercase tracking-wider text-accent">
                      Needs you
                    </span>
                  ) : null}
                </div>
                <div
                  className={cn(
                    'text-[13px] leading-relaxed text-text',
                    ((isQuestion && !answered) || isPriority) && 'border-l-2 pl-3',
                    isQuestion && !answered && 'border-accent',
                    isPriority && 'border-orange-500/60',
                  )}
                >
                  {m.role === 'operator' ? (
                    <div className="whitespace-pre-wrap">{m.text}</div>
                  ) : (
                    <Markdown>{m.text}</Markdown>
                  )}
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
              </div>
            );
          })
        )}
        {status ? <Thinking label={status.label} detail={status.detail} /> : null}
      </div>

      <div className="flex-none p-3">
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
        <div
          className={cn(
            'flex flex-col gap-2 rounded-xl border bg-bg px-3 py-2.5 transition-colors',
            dragOver ? 'border-accent' : 'border-border2 focus-within:border-accent',
          )}
        >
          {files.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {files.map((pf) => (
                <div
                  key={pf.id}
                  className="flex items-center gap-1 rounded-md border border-border bg-panel px-2 py-0.5 font-mono text-[10px] text-muted"
                >
                  <span className="max-w-[140px] truncate">{pf.file.name}</span>
                  <span className="text-faint">{formatBytes(pf.file.size)}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${pf.file.name}`}
                    className="ml-0.5 text-faint hover:text-text"
                    onClick={() => removeFile(pf.id)}
                  >
                    <Icon name="close" size={10} />
                  </button>
                </div>
              ))}
            </div>
          ) : null}
          <textarea
            ref={inputRef}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void submit(); }
            }}
            rows={1}
            placeholder="Message the orchestrator..."
            className="max-h-[160px] min-h-6 w-full resize-none bg-transparent p-0 text-[13px] leading-relaxed text-text outline-none placeholder:text-faint"
          />
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label="Attach file"
                className="flex h-8 w-8 items-center justify-center rounded-lg text-faint transition-colors hover:bg-elev hover:text-text"
                onClick={() => fileRef.current?.click()}
                data-tip="Attach file"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-4 w-4" strokeWidth="1.5">
                  <path d="M14 8.5l-5.5 5.5a3.5 3.5 0 0 1-5-5l6-6a2.5 2.5 0 0 1 3.5 3.5l-5.5 5.5a1 1 0 0 1-1.5-1.5L11 5.5" />
                </svg>
              </button>
              <button
                type="button"
                onClick={() => setPriority((p) => !p)}
                aria-label="Priority message"
                aria-pressed={priority}
                className={cn(
                  'flex h-8 w-8 items-center justify-center rounded-lg text-sm font-bold transition-colors',
                  priority
                    ? 'bg-orange-500/15 text-orange-400'
                    : 'text-faint hover:bg-elev hover:text-text',
                )}
                data-tip="Priority message"
              >
                !
              </button>
            </div>
            <div className="flex items-center gap-2">
              {uploading ? (
                <span className="font-mono text-[10px] text-faint">Uploading...</span>
              ) : null}
              <button
                type="button"
                aria-label="Send"
                onClick={() => void submit()}
                disabled={(!text.trim() && !files.length) || uploading}
                className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-accent-ink transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-30"
                data-tip="Send"
              >
                <Icon name="steer" size={15} />
              </button>
            </div>
          </div>
        </div>
        <div className="mt-1.5 px-1 font-mono text-[10px] text-faint">
          <span className="text-muted">Enter</span> to send
          <span className="mx-1 text-border2">·</span>
          <span className="text-muted">Shift+Enter</span> for a new line
          {priority ? <span className="ml-1 text-orange-400">· priority</span> : null}
        </div>
      </div>
    </div>
  );
}
