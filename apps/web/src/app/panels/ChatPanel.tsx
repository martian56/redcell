import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { cn } from '@/lib/cn';
import { useUI } from '@/store/ui';
import { useChat, useFindings, useLoot, useRunEvents } from '@/features/hooks';
import { useApi } from '@/lib/api';
import { Empty } from '@/components/ui/primitives';
import { Icon } from '@/components/ui/Icon';
import { Markdown } from '@/components/ui/Markdown';
import { Thinking } from '@/components/ui/Thinking';
import type { ChatAttachment, EventMsg, Finding, LootItem } from '@redcell/api-client';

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

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      aria-label={copied ? 'Copied' : 'Copy message'}
      className="flex h-6 w-6 items-center justify-center rounded text-faint transition-colors hover:bg-elev hover:text-text"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? (
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-3.5 w-3.5 text-accent" strokeWidth="1.75">
          <path d="M3.5 8.5l3 3 6-7" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      ) : (
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-3.5 w-3.5" strokeWidth="1.5">
          <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
          <path d="M3.5 10.5A1.5 1.5 0 0 1 2.5 9V3.5A1.5 1.5 0 0 1 4 2h5a1.5 1.5 0 0 1 1.5 1.5" />
        </svg>
      )}
    </button>
  );
}

function formatStamp(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay
    ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function PlusMenu({
  findings,
  loot,
  onUpload,
  onInsert,
  onClose,
}: {
  findings: Finding[];
  loot: LootItem[];
  onUpload: () => void;
  onInsert: (ref: string) => void;
  onClose: () => void;
}) {
  const [view, setView] = useState<'root' | 'finding' | 'loot'>('root');
  const [q, setQ] = useState('');

  const rows =
    view === 'finding'
      ? findings
          .filter((f) => `${f.id} ${f.title} ${f.location}`.toLowerCase().includes(q.toLowerCase()))
          .map((f) => ({ key: f.id, label: f.title, meta: `${f.id} · ${f.severity}`, ref: `[finding ${f.id}: ${f.title}]` }))
      : view === 'loot'
        ? loot
            .filter((l) => `${l.kind} ${l.label} ${l.value}`.toLowerCase().includes(q.toLowerCase()))
            .map((l) => ({ key: l.id, label: l.label, meta: l.kind, ref: `[loot ${l.kind}: ${l.label}]` }))
        : [];

  return (
    <>
      <button
        type="button"
        aria-label="Close menu"
        className="fixed inset-0 z-10 cursor-default"
        onClick={onClose}
      />
      <div className="absolute bottom-full left-0 z-20 mb-2 w-72 overflow-hidden rounded-xl border border-border2 bg-panel shadow-lg">
        {view === 'root' ? (
          <div className="py-1">
            <button
              type="button"
              className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-text hover:bg-elev"
              onClick={() => { onUpload(); onClose(); }}
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-4 w-4 text-muted" strokeWidth="1.5">
                <path d="M8 10.5V3M4.5 6L8 2.5 11.5 6M3 12.5h10" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              Upload a file
            </button>
            <button
              type="button"
              className="flex w-full items-center justify-between gap-2.5 px-3 py-2 text-left text-[13px] text-text hover:bg-elev"
              onClick={() => { setView('finding'); setQ(''); }}
            >
              <span className="flex items-center gap-2.5">
                <Icon name="findings" size={16} />
                Reference a finding
              </span>
              <span className="font-mono text-[10px] text-faint">{findings.length}</span>
            </button>
            <button
              type="button"
              className="flex w-full items-center justify-between gap-2.5 px-3 py-2 text-left text-[13px] text-text hover:bg-elev"
              onClick={() => { setView('loot'); setQ(''); }}
            >
              <span className="flex items-center gap-2.5">
                <Icon name="loot" size={16} />
                Reference loot
              </span>
              <span className="font-mono text-[10px] text-faint">{loot.length}</span>
            </button>
          </div>
        ) : (
          <div className="flex flex-col">
            <button
              type="button"
              className="flex items-center gap-1.5 border-b border-border px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-text"
              onClick={() => setView('root')}
            >
              <span aria-hidden>‹</span> {view === 'finding' ? 'Findings' : 'Loot'}
            </button>
            <input
              autoFocus
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search..."
              className="border-b border-border bg-transparent px-3 py-2 text-[12px] text-text outline-none placeholder:text-faint"
            />
            <div className="max-h-56 overflow-auto py-1">
              {rows.length === 0 ? (
                <div className="px-3 py-3 text-center text-[12px] text-faint">Nothing here yet.</div>
              ) : (
                rows.map((r) => (
                  <button
                    type="button"
                    key={r.key}
                    className="flex w-full flex-col gap-0.5 px-3 py-1.5 text-left hover:bg-elev"
                    onClick={() => { onInsert(r.ref); onClose(); }}
                  >
                    <span className="truncate text-[12px] text-text">{r.label}</span>
                    <span className="font-mono text-[10px] text-faint">{r.meta}</span>
                  </button>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </>
  );
}

export function ChatPanel() {
  const runId = useUI((s) => s.activeRunId);
  const sessionId = useUI((s) => s.activeSessionId);
  const { messages, send } = useChat(runId);
  const events = useRunEvents(runId, 12);
  const { data: findings } = useFindings(sessionId);
  const { data: loot } = useLoot(sessionId);
  const api = useApi();
  const [text, setText] = useState('');
  const [pending, setPending] = useState(false);
  const [priority, setPriority] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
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
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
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

  const insertRef = (ref: string) => {
    setText((t) => (t && !t.endsWith(' ') ? `${t} ${ref} ` : `${t}${ref} `));
    inputRef.current?.focus();
  };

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
          'min-h-0 flex-1 overflow-auto px-4 py-6',
          dragOver && 'ring-2 ring-inset ring-accent/40',
        )}
      >
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-5">
        {messages.length === 0 && !pending ? (
          <Empty>Steer the run. Tell the orchestrator to focus, exploit, escalate, or explain.</Empty>
        ) : (
          messages.map((m, i) => {
            const isQuestion = m.role === 'assistant' && !!m.options?.length;
            const answered = isQuestion && answeredBefore(i);
            const isPriority = m.role === 'operator' && m.priority;
            const isUser = m.role === 'operator';
            return (
              <div
                key={m.id}
                className={cn('msg-in group flex flex-col', isUser ? 'items-end' : 'items-start')}
              >
                {isPriority || (isQuestion && !answered) ? (
                  <div className="mb-1 flex items-center gap-2">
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
                ) : null}
                <div
                  className={cn(
                    isUser
                      ? 'max-w-[85%] rounded-2xl rounded-br-md bg-accent-dim px-3.5 py-2 text-[13px] leading-relaxed text-accent-ink'
                      : 'w-full text-[13px] leading-relaxed text-text',
                    isPriority && 'border border-orange-500/50',
                    !isUser && isQuestion && !answered && 'border-l-2 border-accent pl-3',
                  )}
                >
                  {isUser ? (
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
                <div
                  className={cn(
                    'mt-1 flex items-center gap-1.5 opacity-0 transition-opacity group-hover:opacity-100',
                    isUser ? 'flex-row-reverse' : 'flex-row',
                  )}
                >
                  <CopyButton text={m.text} />
                  <span className="font-mono text-[10px] text-faint">{formatStamp(m.ts)}</span>
                </div>
              </div>
            );
          })
        )}
        {status ? <Thinking label={status.label} detail={status.detail} /> : null}
        </div>
      </div>

      <div className="flex-none px-4 pb-4 pt-1">
        <div className="mx-auto w-full max-w-3xl">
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
            'rounded-2xl border bg-bg px-2 py-1.5 shadow-sm transition-colors',
            priority
              ? 'border-orange-500'
              : dragOver
                ? 'border-accent'
                : 'border-border2 focus-within:border-accent',
          )}
        >
          {files.length > 0 ? (
            <div className="flex flex-wrap gap-1.5 px-1 pb-1.5 pt-1">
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
          <div className="flex items-end gap-1.5">
            <div className="relative flex-none">
              <button
                type="button"
                aria-label="Add context"
                aria-expanded={menuOpen}
                className={cn(
                  'flex h-8 w-8 items-center justify-center rounded-lg transition-colors',
                  menuOpen ? 'bg-elev text-text' : 'text-muted hover:bg-elev hover:text-text',
                )}
                onClick={() => setMenuOpen((o) => !o)}
                data-tip="Add context"
              >
                <Icon name="plus" size={16} />
              </button>
              {menuOpen ? (
                <PlusMenu
                  findings={findings ?? []}
                  loot={loot ?? []}
                  onUpload={() => fileRef.current?.click()}
                  onInsert={insertRef}
                  onClose={() => setMenuOpen(false)}
                />
              ) : null}
            </div>
            <textarea
              ref={inputRef}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void submit(); }
              }}
              rows={1}
              placeholder="Message the orchestrator..."
              className="max-h-[160px] min-h-8 flex-1 resize-none bg-transparent py-1.5 text-[13px] leading-relaxed text-text outline-none placeholder:text-faint"
            />
            <button
              type="button"
              onClick={() => setPriority((p) => !p)}
              aria-label="Priority message"
              aria-pressed={priority}
              className={cn(
                'flex h-8 w-8 flex-none items-center justify-center rounded-lg text-sm font-bold transition-colors',
                priority
                  ? 'bg-orange-500/15 text-orange-400'
                  : 'text-faint hover:bg-elev hover:text-text',
              )}
              data-tip="Priority message"
            >
              !
            </button>
            <button
              type="button"
              aria-label="Send"
              onClick={() => void submit()}
              disabled={(!text.trim() && !files.length) || uploading}
              className="flex h-8 w-8 flex-none items-center justify-center rounded-lg bg-accent text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-30"
              data-tip={uploading ? 'Uploading...' : 'Send'}
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" className="h-4 w-4" strokeWidth="2">
                <path d="M8 13V3M3.5 7.5L8 3l4.5 4.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </div>
        </div>
        </div>
      </div>
    </div>
  );
}
