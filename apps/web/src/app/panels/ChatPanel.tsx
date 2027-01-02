import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useConsoleNavigate } from '@/lib/popout';
import { copyText } from '@/lib/clipboard';
import { cn } from '@/lib/cn';
import { useUI } from '@/store/ui';
import { Button, Spinner } from '@/components/ui/primitives';
import { draftPlaybooks, readDraft, useChatDrafts } from '@/store/chatDrafts';
import {
  REPLY_WAIT_MS,
  useChatQueue,
  useDecideInterceptionEvent,
  useFindings,
  useHelpers,
  useInterceptionEvents,
  useKnowledgeUses,
  useLoot,
  useReplyInProgress,
  useRun,
  useRunControls,
  useRunEvents,
  useRuns,
  useSession,
  useSessionChat,
  useSkills,
  useStopReply,
} from '@/features/hooks';
import { useApi } from '@/lib/api';
import { errorDetail, errorStatus } from '@/lib/errors';
import { shortDate, timeAgo } from '@/lib/format';
import {
  MAX_PLAYBOOKS_PER_MESSAGE,
  filterSlashItems,
  playbookItems,
  playbooksForKind,
  removeToken,
  slashToken,
} from '@/lib/slashCommands';
import { Icon } from '@/components/ui/Icon';
import { LoadError } from '@/components/ui/LoadError';
import { Markdown, type MarkdownImage } from '@/components/ui/Markdown';
import { MessageComposer } from '@/components/ui/MessageComposer';
import { Thinking } from '@/components/ui/Thinking';
import { SlashMenu, type ChatCommand } from '@/components/ui/SlashMenu';
import { toast } from '@/components/ui/toast';
import { NewRunDialog } from '../NewRunDialog';
import { SettingsCard, StartCard } from '../session/SettingsCard';
import { useAssessmentUpload } from '../session/AssessmentFiles';
import { QUICK_STARTS } from '../session/quickStarts';
import { useStartRun } from '../session/useStartRun';
import { liveRunOf } from '../useConsoleRun';
import { useWorkspace } from '@/store/workspace';
import type { ChatAttachment, ChatMessage, EventMsg, InterceptionEvent, Run } from '@redcell/api-client';
import { CallArguments } from './interceptionArgs';
import {
  ImageThumb,
  Lightbox,
  MessageAttachments,
  PendingRows,
  referencedIds,
  showsInline,
} from './chat/Attachments';
import { useDraftFiles, useDraftPendingFiles } from './chat/pending';
import { SpeakButton } from './chat/speak';
import { KnowledgeUsed } from './chat/KnowledgeUsed';
import { ChatCompactionRow } from './chat/CompactionNote';
import { ContextMeter } from './chat/ContextMeter';
import { QueueAnnouncer, QueuedMessages } from './chat/QueuedMessages';
import { useCompactContext, useCompactionNotes, useRunContext } from '@/features/contextHooks';
import { hasContext } from '@/features/usage';
import type { KnowledgeUse } from '@/lib/knowledge';
import { compactCommand, type ChatCompaction } from '@/lib/compaction';
import { AutoReadPref, ReadAloudBar, ReadAloudPrefs } from './chat/ReadAloudControls';
import { ReplyAnnouncer } from './chat/ReplyAnnouncer';
import { useReadAloud } from '@/store/readAloud';
import { Reconnecting } from '@/components/ui/Reconnecting';
import { MicButton, VoiceBar, canRecord, useVoiceMessage } from './chat/voice';

const MAX_FOCUS = 1000;
const LIVE_WAIT_MS = 2 * 60_000;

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
        void copyText(text).then((ok) => {
          if (!ok) return;
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? (
        <Icon name="check" className="h-3.5 w-3.5 text-accent" />
      ) : (
        <Icon name="copy" className="h-3.5 w-3.5" />
      )}
    </button>
  );
}

function dayLabel(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return 'Today';
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return 'Yesterday';
  return d.toLocaleDateString([], { month: 'short', day: 'numeric', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' });
}

export function runDividerLabel(run: Run | undefined, firstTs: string): string {
  const date = shortDate(run?.startedAt ?? firstTs);
  const name = run?.name ?? 'Earlier run';
  return date ? `${name}, ${date}` : name;
}

export function startsRun(messages: ChatMessage[], i: number): boolean {
  const prev = messages[i - 1];
  const m = messages[i];
  return !!m && (!prev || prev.runId !== m.runId);
}

export type ThreadRow =
  | { kind: 'message'; message: ChatMessage; index: number; divider: boolean; opened?: boolean }
  | { kind: 'empty'; run: Run };

export type ChatRow =
  | ThreadRow
  | { kind: 'knowledge'; runId: string; uses: KnowledgeUse[]; divider: boolean }
  | { kind: 'compaction'; runId: string; note: ChatCompaction; divider: boolean };

const LIVE_RUN = new Set<Run['status']>(['queued', 'running', 'paused']);

export function threadRows(messages: ChatMessage[], runs: Run[] | undefined): ThreadRow[] {
  const withMessages = new Set(messages.map((m) => m.runId));
  const quiet = (runs ?? [])
    .filter((r) => !withMessages.has(r.id))
    .sort((a, b) => Date.parse(a.startedAt) - Date.parse(b.startedAt));
  const rows: ThreadRow[] = [];
  let q = 0;
  let prevRun: string | null = null;
  messages.forEach((message, index) => {
    while (q < quiet.length && Date.parse(quiet[q]!.startedAt) <= Date.parse(message.ts)) {
      rows.push({ kind: 'empty', run: quiet[q++]! });
      prevRun = null;
    }
    rows.push({ kind: 'message', message, index, divider: prevRun !== message.runId });
    prevRun = message.runId;
  });
  while (q < quiet.length) rows.push({ kind: 'empty', run: quiet[q++]! });
  return rows;
}

const rowRun = (row: ThreadRow): string => (row.kind === 'message' ? row.message.runId : row.run.id);

export function withKnowledge(rows: ThreadRow[], uses: KnowledgeUse[]): ChatRow[] {
  if (!uses.length) return rows;
  const after = new Map<number, KnowledgeUse[]>();
  const opening = new Map<number, KnowledgeUse[]>();
  for (const use of uses) {
    const own = rows.flatMap((row, i) => (rowRun(row) === use.runId ? [i] : []));
    if (!own.length) continue;
    const at = Date.parse(use.ts);
    const earlier = own.filter((i) => {
      const row = rows[i]!;
      return row.kind !== 'message' || Date.parse(row.message.ts) <= at;
    });
    const [slot, index] = earlier.length ? [after, earlier[earlier.length - 1]!] : [opening, own[0]!];
    slot.set(index, [...(slot.get(index) ?? []), use]);
  }
  return rows.flatMap((row, i): ChatRow[] => {
    const before = opening.get(i);
    const next = after.get(i);
    const out: ChatRow[] = [];
    if (before && row.kind === 'message') {
      out.push({ kind: 'knowledge', runId: row.message.runId, uses: before, divider: row.divider });
      out.push({ ...row, divider: false, opened: true });
    } else {
      out.push(row);
    }
    if (next) out.push({ kind: 'knowledge', runId: rowRun(row), uses: next, divider: false });
    return out;
  });
}

function placeOf(row: ChatRow): { runId: string; ts: string } {
  if (row.kind === 'message') return { runId: row.message.runId, ts: row.message.ts };
  if (row.kind === 'empty') return { runId: row.run.id, ts: row.run.startedAt };
  if (row.kind === 'knowledge') return { runId: row.runId, ts: row.uses[0]!.ts };
  return { runId: row.runId, ts: row.note.ts };
}

export function withCompactions(rows: ChatRow[], notes: ChatCompaction[]): ChatRow[] {
  const out = [...rows];
  for (const note of notes) {
    const at = Date.parse(note.ts);
    let first = -1;
    let slot = -1;
    out.forEach((row, i) => {
      const place = placeOf(row);
      if (place.runId !== note.runId) return;
      if (first < 0) first = i;
      if (Date.parse(place.ts) <= at) slot = i;
    });
    if (first < 0) continue;
    const row: ChatRow = { kind: 'compaction', runId: note.runId, note, divider: false };
    const opening = out[first]!;
    if (slot >= 0 || opening.kind === 'empty') {
      out.splice(Math.max(slot, first) + 1, 0, row);
      continue;
    }
    const below = opening.kind === 'message' ? { ...opening, divider: false, opened: true } : { ...opening, divider: false };
    out.splice(first, 1, { ...row, divider: opening.divider }, below);
  }
  return out;
}

export function emptyRunLine(run: Run): string | null {
  if (LIVE_RUN.has(run.status)) return null;
  const reason = run.status === 'failed' || run.status === 'stopped' ? run.failureReason?.trim() : '';
  if (!reason) return 'No messages in this run.';
  return reason[0]!.toUpperCase() + reason.slice(1);
}

export function newestRunId(runs: Run[] | undefined): string | null {
  let newest: Run | null = null;
  for (const r of runs ?? []) if (!newest || Date.parse(r.startedAt) > Date.parse(newest.startedAt)) newest = r;
  return newest?.id ?? null;
}

function RunDivider({ label, runId, current }: { label: string; runId: string; current: boolean }) {
  return (
    <div
      data-run-divider={runId}
      aria-current={current ? 'true' : undefined}
      className={cn('flex items-center gap-3 text-[11.5px]', current ? 'text-text' : 'text-faint')}
    >
      <span className="h-px flex-1 bg-border" />
      <span className="min-w-0 truncate">{label}</span>
      <span className="h-px flex-1 bg-border" />
    </div>
  );
}

export function QuickStarts({ onPick }: { onPick: (value: string) => void }) {
  return (
    <div className="mt-4 flex flex-wrap justify-center gap-x-5 gap-y-2">
      {QUICK_STARTS.map((q) => (
        <button
          type="button"
          key={q.label}
          className="text-[12.5px] text-faint transition-colors hover:text-text"
          onClick={() => onPick(q.value)}
        >
          {q.label}
        </button>
      ))}
    </div>
  );
}

const STARTERS_ACTIVE = [
  'Explain your current plan',
  'Summarize what you have found so far',
  'Focus on the highest-risk service first',
  'What is still untested?',
];

const STARTERS_DONE = [
  'Summarize what you found',
  'What is still untested?',
  'Retest the critical findings',
  'Dig into the weakest host',
];

function formatStamp(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  return sameDay ? time : `${shortDate(ts)}, ${time}`;
}

function PlusMenu({
  sessionId,
  onUpload,
  onAssessment,
  onInsert,
  onClose,
  readAloud,
}: {
  sessionId: string | null;
  readAloud: boolean;
  onUpload: () => void;
  onAssessment: () => void;
  onInsert: (ref: string) => void;
  onClose: () => void;
}) {
  const { data: findings } = useFindings(sessionId);
  const { data: loot } = useLoot(sessionId);
  const [view, setView] = useState<'root' | 'finding' | 'loot' | 'voice'>('root');
  const [q, setQ] = useState('');

  const rows =
    view === 'finding'
      ? (findings ?? [])
          .filter((f) => `${f.id} ${f.title} ${f.location}`.toLowerCase().includes(q.toLowerCase()))
          .map((f) => ({ key: f.id, label: f.title, meta: `${f.id} · ${f.severity}`, ref: `[finding ${f.id}: ${f.title}]` }))
      : view === 'loot'
        ? (loot ?? [])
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
              <Icon name="image" className="h-4 w-4 text-muted" />
              Add image or file
            </button>
            <button
              type="button"
              className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-text hover:bg-elev"
              onClick={() => { onAssessment(); onClose(); }}
            >
              <Icon name="file" className="h-4 w-4 text-muted" />
              Add an assessment file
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
              <span className="font-mono text-[10px] text-faint">{findings?.length}</span>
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
              <span className="font-mono text-[10px] text-faint">{loot?.length}</span>
            </button>
            {readAloud ? (
              <button
                type="button"
                className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-text hover:bg-elev"
                onClick={() => setView('voice')}
              >
                <Icon name="speaker" className="h-4 w-4 text-muted" />
                Read aloud
              </button>
            ) : null}
          </div>
        ) : view === 'voice' ? (
          <div className="flex flex-col">
            <button
              type="button"
              className="flex items-center gap-1.5 border-b border-border px-3 py-2 text-left text-[12px] font-medium text-muted hover:text-text"
              onClick={() => setView('root')}
            >
              <Icon name="chevronLeft" size={12} /> Read aloud
            </button>
            <div className="px-3 [&_.formrow]:py-2.5">
              <ReadAloudPrefs />
              <AutoReadPref />
            </div>
          </div>
        ) : (
          <div className="flex flex-col">
            <button
              type="button"
              className="flex items-center gap-1.5 border-b border-border px-3 py-2 text-left text-[12px] font-medium text-muted hover:text-text"
              onClick={() => setView('root')}
            >
              <Icon name="chevronLeft" size={12} /> {view === 'finding' ? 'Findings' : 'Loot'}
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

function PlaybookChip({ name, onRemove }: { name: string; onRemove: () => void }) {
  return (
    <span className="flex max-w-full items-center gap-1 rounded-full border border-border bg-panel2 py-0.5 pl-2.5 pr-1 text-[12px] text-text">
      <span className="min-w-0 truncate">{name}</span>
      <button
        type="button"
        aria-label={`Remove playbook ${name}`}
        className="grid h-5 w-5 flex-none place-items-center rounded-full text-faint hover:bg-elev hover:text-text"
        onClick={onRemove}
      >
        <Icon name="close" size={10} />
      </button>
    </span>
  );
}

function ApprovalPromptCard({
  sessionId,
  event,
  flashed,
}: {
  sessionId: string;
  event: InterceptionEvent;
  flashed: boolean;
}) {
  const { decide, isDeciding } = useDecideInterceptionEvent(sessionId, event.id);
  const send = (status: 'approved' | 'denied', approveToolForRun = false) =>
    decide.mutate(
      approveToolForRun
        ? { status, approveToolForRun: true }
        : { status },
    );

  return (
    <div
      data-approval-id={event.id}
      className={cn(
        'msg-in rounded-xl border border-border2 bg-panel2 px-4 py-3 text-text',
        flashed && 'q-flash',
      )}
    >
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="pill waiting pointer-events-none">
          <span className="d" />
          Waiting for approval
        </span>
        <span className="font-mono text-[12.5px] font-semibold text-text">{event.toolName}</span>
        <span className="font-mono text-[11px] text-faint">
          {event.ruleId ? event.ruleId.slice(0, 12) : 'supervised'}
        </span>
        <span className="ml-auto font-mono text-[11px] text-faint">{timeAgo(event.createdAt)}</span>
      </div>
      <div className="mb-3 rounded-lg border border-border bg-bg2 px-3 py-2 font-mono text-[11.5px]">
        <CallArguments args={event.arguments} />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="primary"
          className="h-7 px-3 text-[12px]"
          disabled={isDeciding}
          aria-busy={isDeciding}
          onClick={() => send('approved')}
        >
          Approve
        </Button>
        <Button
          variant="default"
          className="h-7 px-3 text-[12px]"
          disabled={isDeciding}
          aria-busy={isDeciding}
          data-tip={`Auto-approve ${event.toolName} calls for the rest of this run`}
          onClick={() => send('approved', true)}
        >
          Approve all of this kind for this run
        </Button>
        <Button
          variant="danger"
          className="h-7 px-3 text-[12px]"
          disabled={isDeciding}
          aria-busy={isDeciding}
          onClick={() => send('denied')}
        >
          Deny
        </Button>
      </div>
    </div>
  );
}

export function ChatPanel() {
  const runId = useUI((s) => s.activeRunId);
  const sessionId = useUI((s) => s.activeSessionId);
  const { data: runs } = useRuns(sessionId);
  const { data: run } = useRun(runId);
  const liveRun = liveRunOf(runs);
  const otherLive = liveRun && liveRun.id !== runId && run?.kind !== 'planning' ? liveRun : null;
  const chatRunId = otherLive?.id ?? runId;
  const { messages, liveReply, send: sendMessage, loaded, failed, retry: reload } = useSessionChat(sessionId, chatRunId);
  const {
    queued,
    failed: queueFailed,
    retry: reloadQueue,
    add: addQueued,
    remove: unqueue,
    sendNow,
  } = useChatQueue(chatRunId, messages);
  const send = async (...args: Parameters<typeof sendMessage>) => {
    const msg = await sendMessage(...args);
    if (msg?.queued) addQueued(msg);
  };
  const events = useRunEvents(chatRunId, 12);
  const knowledgeUses = useKnowledgeUses(sessionId, chatRunId);
  const compactionNotes = useCompactionNotes(sessionId, chatRunId);
  const { data: context } = useRunContext(chatRunId);
  const compactable = hasContext(context?.agent);
  const { mutate: compact, mutateAsync: compactAsync, isPending: compacting } = useCompactContext(chatRunId);
  const runReveal = useUI((s) => s.runReveal);
  const questionFocus = useUI((s) => s.questionFocus);
  const questionHandled = useUI((s) => s.questionHandled);
  const approvalFocus = useUI((s) => s.approvalFocus);
  const approvalHandled = useUI((s) => s.approvalHandled);
  const { data: chatRun } = useRun(otherLive ? chatRunId : null);
  const activeWait = (otherLive ? chatRun : run)?.waitingForOperator ?? null;
  const waitingOn = activeWait?.kind === 'approval' ? null : (activeWait?.messageId ?? null);
  const { data: session } = useSession(sessionId);
  const { data: skills } = useSkills();
  const controls = useRunControls();
  const navigate = useConsoleNavigate();
  const api = useApi();
  const qc = useQueryClient();
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const { start: startRun, pending: starting } = useStartRun(sessionId);
  const addAssessment = useAssessmentUpload(sessionId ?? '');
  const planning = session?.status === 'planning' && run?.kind === 'planning';
  const {
    data: pendingInterceptions,
    dataUpdatedAt: interceptionsUpdatedAt,
    refetch: refetchInterceptions,
  } = useInterceptionEvents(!planning ? sessionId : null, 'pending');
  const pendingApprovals = useMemo(
    () =>
      (pendingInterceptions ?? [])
        .filter((ev) => !chatRunId || ev.runId === chatRunId)
        .sort((a, b) => Date.parse(a.createdAt) - Date.parse(b.createdAt)),
    [pendingInterceptions, chatRunId],
  );
  const waitingForApproval = pendingApprovals.length > 0 || activeWait?.kind === 'approval';
  const draftKey = sessionId ?? runId ?? '';
  const [text, setText] = useState(() => readDraft(draftKey));
  const [caret, setCaret] = useState(0);
  const draftKeyRef = useRef(draftKey);
  const typed = useRef(text);
  useEffect(() => {
    typed.current = text;
    if (draftKeyRef.current !== draftKey) {
      draftKeyRef.current = draftKey;
      setText(readDraft(draftKey));
      return;
    }
    useChatDrafts.getState().setDraft(draftKey, text);
  }, [draftKey, text]);
  useEffect(
    () =>
      useChatDrafts.subscribe(({ drafts }) => {
        const saved = drafts[draftKey] ?? '';
        if (!saved.trim() || typed.current.trim()) return;
        setText(saved);
        setCaret(saved.length);
      }),
    [draftKey],
  );
  const playbooks = useChatDrafts((s) => draftPlaybooks(s, draftKey));
  const setPlaybooks = useCallback(
    (next: string[]) => useChatDrafts.getState().setPlaybooks(draftKey, next),
    [draftKey],
  );
  const priority = useChatDrafts((s) => s.priority[draftKey] ?? false);
  const setPriority = useCallback(
    (next: boolean) => useChatDrafts.getState().setPriority(draftKey, next),
    [draftKey],
  );
  const [dismissedAt, setDismissedAt] = useState<number | null>(null);
  const [slashIndex, setSlashIndex] = useState(0);
  const [newRunOpen, setNewRunOpen] = useState(false);
  const composerRef = useRef<HTMLDivElement>(null);
  const listId = useId();
  const nextCaret = useRef<number | null>(null);
  const chatStatus = otherLive ? otherLive.status : run?.status;
  const runIsLive = chatStatus === 'running' || chatStatus === 'queued' || chatStatus === 'paused';
  const [expecting, setPending] = useState(false);
  const replying = useReplyInProgress(chatRunId, expecting, messages[messages.length - 1]);
  const pending = expecting || !!replying;
  const [retrying, setRetrying] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuWrap = useRef<HTMLDivElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const [viewing, setViewing] = useState<ChatAttachment | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const inlineByMessage = useMemo(() => {
    const byId = new Map<string, { hidden: Set<string>; images: Record<string, MarkdownImage> }>();
    for (const m of messages) {
      if (m.role === 'operator' || !m.attachments?.length) continue;
      const refs = referencedIds(m.text);
      const drawn = m.attachments.filter((a) => refs.has(a.fileId) && showsInline(a));
      if (!drawn.length) continue;
      byId.set(m.id, {
        hidden: new Set(drawn.map((a) => a.fileId)),
        images: Object.fromEntries(
          drawn.map((a) => [a.fileId, { render: () => <ImageThumb att={a} onOpen={setViewing} large /> }]),
        ),
      });
    }
    return byId;
  }, [messages]);
  const [atBottom, setAtBottom] = useState(true);
  const scroller = useRef<HTMLDivElement | null>(null);
  const [scrollerEl, setScrollerEl] = useState<HTMLDivElement | null>(null);
  const attachScroller = useCallback((el: HTMLDivElement | null) => {
    scroller.current = el;
    setScrollerEl(el);
  }, []);
  const fileRef = useRef<HTMLInputElement>(null);
  const assessmentRef = useRef<HTMLInputElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const stick = useRef(true);

  const toBottom = useCallback((smooth: boolean) => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' });
  }, []);

  useEffect(() => {
    if (stick.current) toBottom(true);
  }, [messages.length, knowledgeUses.length, pendingApprovals.length, queued.length, pending, toBottom]);

  const placedFor = useRef<string | null>(null);
  const revealN = runReveal && runReveal.runId === runId ? runReveal.n : 0;
  useEffect(() => {
    const key = `${runId}:${revealN}`;
    if (questionFocus || !runId || !loaded || !runs || placedFor.current === key) return;
    const el = scroller.current;
    if (!el || !scrollerEl) return;
    if (runId === newestRunId(runs)) {
      placedFor.current = key;
      stick.current = true;
      setAtBottom(true);
      toBottom(false);
      return;
    }
    const divider = el.querySelector<HTMLElement>(`[data-run-divider="${CSS.escape(runId)}"]`);
    if (!divider) return;
    placedFor.current = key;
    stick.current = false;
    setAtBottom(false);
    const top = divider.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
    el.scrollTo({ top: Math.max(0, top - 16), behavior: 'auto' });
  }, [questionFocus, runId, revealN, loaded, runs, messages.length, scrollerEl, toBottom]);

  const answering = useRef(new Set<string>());
  const focusedFor = useRef(0);
  const [flash, setFlash] = useState<string | null>(null);
  useEffect(() => {
    if (!questionFocus || focusedFor.current === questionFocus.n || !loaded || !scrollerEl) return;
    const target = scrollerEl.querySelector<HTMLElement>(
      `[data-msg-id="${CSS.escape(questionFocus.messageId)}"]`,
    );
    focusedFor.current = questionFocus.n;
    questionHandled(questionFocus.n);
    if (!target) return;
    placedFor.current = `${runId}:${revealN}`;
    stick.current = false;
    setAtBottom(false);
    target.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
    setFlash(questionFocus.messageId);
  }, [questionFocus, questionHandled, loaded, scrollerEl, runId, revealN, messages.length]);
  useEffect(() => {
    if (!flash) return;
    const t = setTimeout(() => setFlash(null), 2400);
    return () => clearTimeout(t);
  }, [flash]);

  const focusedApprovalFor = useRef(0);
  const approvalCheck = useRef({ n: 0, since: 0 });
  const [approvalFlash, setApprovalFlash] = useState<string | null>(null);
  useEffect(() => {
    if (!approvalFocus || focusedApprovalFor.current === approvalFocus.n || !scrollerEl) return;
    const target = scrollerEl.querySelector<HTMLElement>(
      `[data-approval-id="${CSS.escape(approvalFocus.eventId)}"]`,
    );
    if (!target) {
      if (planning || !sessionId) return;
      if (approvalCheck.current.n !== approvalFocus.n) {
        approvalCheck.current = { n: approvalFocus.n, since: interceptionsUpdatedAt };
        void refetchInterceptions();
        return;
      }
      if (interceptionsUpdatedAt <= approvalCheck.current.since) return;
      if (pendingInterceptions?.some((ev) => ev.id === approvalFocus.eventId)) return;
    }
    focusedApprovalFor.current = approvalFocus.n;
    approvalHandled?.(approvalFocus.n);
    if (!target) return;
    placedFor.current = `${runId}:${revealN}`;
    stick.current = false;
    setAtBottom(false);
    target.scrollIntoView?.({ block: 'center', behavior: 'smooth' });
    setApprovalFlash(approvalFocus.eventId);
  }, [
    approvalFocus,
    approvalHandled,
    interceptionsUpdatedAt,
    pendingApprovals,
    pendingInterceptions,
    planning,
    refetchInterceptions,
    revealN,
    runId,
    scrollerEl,
    sessionId,
  ]);
  useEffect(() => {
    if (!approvalFlash) return;
    const t = setTimeout(() => setApprovalFlash(null), 2400);
    return () => clearTimeout(t);
  }, [approvalFlash]);

  const resumedFor = useRef<string | null>(null);
  useEffect(() => {
    if (!loaded || !chatRunId || !chatStatus || resumedFor.current === chatRunId) return;
    resumedFor.current = chatRunId;
    const last = messages[messages.length - 1];
    if (runIsLive || last?.role !== 'operator' || last.runId !== chatRunId) return;
    if (Date.now() - Date.parse(last.ts) < REPLY_WAIT_MS) setPending(true);
  }, [loaded, chatRunId, chatStatus, runIsLive, messages]);

  const wasQueued = useRef(new Set<string>());
  useEffect(() => {
    queued.forEach((m) => wasQueued.current.add(m.id));
    const last = messages[messages.length - 1];
    if (!last) return;
    if (queued.length) setPending(last.card?.type !== 'retry');
    else if (last.role === 'assistant') setPending(false);
    else if (wasQueued.current.has(last.id)) setPending(true);
  }, [messages, queued]);

  const cardCount = messages.filter((m) => m.card).length;
  useEffect(() => {
    if (!sessionId || cardCount === 0) return;
    void qc.invalidateQueries({ queryKey: ['session', sessionId] });
  }, [cardCount, sessionId, qc]);
  useEffect(() => {
    if (!pending) return;
    const t = setTimeout(() => setPending(false), runIsLive ? LIVE_WAIT_MS : REPLY_WAIT_MS);
    return () => clearTimeout(t);
  }, [pending, messages.length, runIsLive]);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const at = document.activeElement;
      if (at === document.body || menuWrap.current?.contains(at)) menuButton.current?.focus();
      setMenuOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [menuOpen]);

  useEffect(() => {
    const el = inputRef.current;
    const pos = nextCaret.current;
    if (!el || pos === null) return;
    nextCaret.current = null;
    el.focus();
    el.setSelectionRange(pos, pos);
    setCaret(pos);
  }, [text]);

  const token = slashToken(text, caret);
  const tokenStart = token?.start ?? null;
  const tokenQuery = token?.query ?? null;

  useEffect(() => {
    if (tokenStart === null || tokenStart === dismissedAt) return;
    const onDown = (e: MouseEvent) => {
      if (composerRef.current && !composerRef.current.contains(e.target as Node)) setDismissedAt(tokenStart);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [tokenStart, dismissedAt]);

  const { data: helpers } = useHelpers(chatRunId, { enabled: !!chatRunId });
  const hearing = helpers?.find((x) => x.task === 'hear_audio');
  const speaking = helpers?.find((x) => x.task === 'speak');
  const recordable = useMemo(() => canRecord(), []);

  const upload = useCallback(
    (file: File) => {
      if (!sessionId) return Promise.reject(new Error('This chat has no session yet.'));
      return api.files.attach(sessionId, file, file.name);
    },
    [api, sessionId],
  );
  const discard = useCallback((fileId: string) => api.files.remove(fileId), [api]);
  const pendingFiles = useDraftPendingFiles(draftKey, upload, discard);
  const { files, add: addFiles, remove: removeFile } = pendingFiles;

  const sendVoice = useCallback(
    async (said: string, att: ChatAttachment) => {
      stick.current = true;
      setPending(true);
      try {
        const sent = send(said, { attachments: [att] });
        useReadAloud.getState().stop();
        await sent;
      } catch (err) {
        setPending(false);
        throw err;
      }
    },
    [send],
  );
  const voice = useVoiceMessage({ sessionId, runId: chatRunId, onSend: sendVoice });

  const onDragOver = useCallback((e: React.DragEvent) => {
    if (!Array.from(e.dataTransfer.types).includes('Files')) return;
    e.preventDefault();
    setDragOver(true);
  }, []);

  const onDragLeave = useCallback((e: React.DragEvent) => {
    if (e.currentTarget.contains(e.relatedTarget as Node | null)) return;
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

  const onScroll = useCallback(() => {
    const el = scroller.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    stick.current = near;
    setAtBottom(near);
  }, []);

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

  const controlRunId = chatRunId;
  const runStatus = chatStatus;
  const stopReply = useStopReply(chatRunId);
  const queueCollapsed = useChatDrafts((s) => s.queueCollapsed[draftKey] ?? false);
  const pauseRun = controls.pause.mutate;
  const resumeRun = controls.resume.mutate;
  const stopRun = controls.stop.mutate;
  const available = useMemo(() => playbooksForKind(skills, session?.kind), [skills, session?.kind]);

  const commands = useMemo<ChatCommand[]>(() => {
    const out: ChatCommand[] = [];
    const cmd = (name: string, description: string, act: () => void, leavesComposer = false) =>
      out.push({ id: `command:${name}`, name, description, group: 'Commands', run: act, leavesComposer });
    const addCompact = () => {
      if (!compactable) return;
      cmd('compact', 'Make room in the context. Press Tab to say what to keep', () => compact(undefined));
      out[out.length - 1]!.takesText = true;
    };
    if (planning) {
      cmd('start', 'Start the run with the current settings', () => void startRun(), true);
      cmd('settings', 'Open the session settings', () => revealPanel('settings'), true);
      addCompact();
      return out;
    }
    const items = playbookItems(available);
    available.forEach((s) => {
      const item = items.find((it) => it.id === `playbook:${s.name}`);
      if (!item) return;
      out.push({
        ...item,
        run: () => {
          if (playbooks.includes(s.name)) return;
          if (playbooks.length >= MAX_PLAYBOOKS_PER_MESSAGE) {
            toast(
              `A message can carry up to ${MAX_PLAYBOOKS_PER_MESSAGE} playbooks. Remove one to add another.`,
              'info',
            );
            return;
          }
          setPlaybooks([...playbooks, s.name]);
        },
      });
    });
    if (sessionId) cmd('new-run', 'Start a new run in this session', () => setNewRunOpen(true), true);
    cmd(
      'priority',
      priority ? 'Send this message without priority' : 'Send this message as a priority interrupt',
      () => setPriority(!priority),
    );
    cmd('settings', 'Open the session settings', () => revealPanel('settings'), true);
    cmd('playbooks', 'Open the playbooks page', () => navigate('/playbooks'), true);
    cmd(
      'report',
      'Open the reports for this session',
      () => navigate(sessionId ? `/reports?session=${sessionId}` : '/reports'),
      true,
    );
    addCompact();
    const which = otherLive ? 'the live run' : 'the run';
    if (controlRunId && runStatus === 'running') cmd('pause', `Pause ${which}`, () => pauseRun(controlRunId));
    if (controlRunId && runStatus && ['paused', 'failed', 'stopped'].includes(runStatus)) {
      cmd('resume', `Resume ${which}`, () => resumeRun(controlRunId));
    }
    if (controlRunId && (runStatus === 'running' || runStatus === 'paused')) {
      cmd('stop', `Stop ${which}`, () => stopRun(controlRunId));
    }
    return out;
  }, [compactable, compact, controlRunId, otherLive, runStatus, sessionId, priority, setPriority, playbooks, setPlaybooks, available, pauseRun, resumeRun, stopRun, navigate, planning, startRun, revealPanel]);

  const slashItems = useMemo(
    () => (tokenQuery === null ? [] : filterSlashItems(commands, tokenQuery)),
    [commands, tokenQuery],
  );
  const slashOpen = token !== null && token.start !== dismissedAt && slashItems.length > 0;
  const slashActive = Math.min(slashIndex, Math.max(slashItems.length - 1, 0));

  useEffect(() => {
    setSlashIndex(0);
  }, [tokenQuery, slashOpen]);

  if (!runId) {
    return (
      <div className="grid h-full place-items-center p-6 text-center">
        <div>
          <div className="text-[15px] font-medium text-text">No run yet</div>
          <div className="mt-1 text-[13px] text-faint">Start a run from the header to talk to the orchestrator.</div>
        </div>
      </div>
    );
  }

  const changeText = (value: string, pos: number) => {
    setText(value);
    setCaret(pos);
    const next = slashToken(value, pos);
    if (!next || next.start !== dismissedAt) setDismissedAt(null);
  };

  const acceptSlash = (item: ChatCommand) => {
    if (token) {
      if (!item.leavesComposer) nextCaret.current = token.start;
      setText(removeToken(text, token));
      setCaret(token.start);
    }
    setDismissedAt(null);
    item.run();
    if (!item.leavesComposer) inputRef.current?.focus();
  };

  const onComposerKey = (e: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (slashOpen && token) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const step = e.key === 'ArrowDown' ? 1 : -1;
        setSlashIndex((slashActive + step + slashItems.length) % slashItems.length);
        return;
      }
      if ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab') {
        e.preventDefault();
        const item = slashItems[slashActive];
        if (item?.takesText && e.key === 'Tab') {
          const typed = `/${item.name} `;
          nextCaret.current = token.start + typed.length;
          setText(text.slice(0, token.start) + typed + text.slice(token.end).replace(/^[ \t]+/, ''));
        } else if (item) acceptSlash(item);
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        setDismissedAt(token.start);
        return;
      }
    }
    if (e.key === 'Backspace' && playbooks.length > 0) {
      const el = e.currentTarget;
      if (el.selectionStart === 0 && el.selectionEnd === 0) {
        e.preventDefault();
        setPlaybooks(playbooks.slice(0, -1));
      }
    }
  };

  const submit = async (value?: string) => {
    const t = (value ?? text).trim();
    const fromComposer = value === undefined;
    const attached = fromComposer ? playbooks : [];
    const command = fromComposer ? compactCommand(t) : null;
    if (command) {
      setText('');
      setCaret(0);
      const askedFrom = draftKey;
      compactAsync(command.focus.slice(0, MAX_FOCUS) || undefined).catch(() => {
        if (!readDraft(askedFrom).trim()) useChatDrafts.getState().setDraft(askedFrom, text);
      });
      return;
    }
    const draftText = text;
    const draftPriority = priority;
    const sentFrom = draftKey;
    if (!t && !(fromComposer && pendingFiles.ready) && !attached.length) return;
    if (!fromComposer) {
      if (answering.current.has(sentFrom)) return;
      answering.current.add(sentFrom);
    }
    const ready = fromComposer ? pendingFiles.take() : [];
    if (fromComposer) {
      setText('');
      setCaret(0);
      setPlaybooks([]);
      setDismissedAt(null);
    }
    const attachments: ChatAttachment[] | undefined = ready.length ? ready.map((f) => f.att!) : undefined;

    stick.current = true;
    setPending(true);
    send(t, {
      ...(attachments ? { attachments } : {}),
      ...(priority ? { priority: true } : {}),
      ...(attached.length ? { playbooks: attached } : {}),
    }).finally(() => {
      if (!fromComposer) answering.current.delete(sentFrom);
    }).then(() => pendingFiles.settle(ready), (err: unknown) => {
      setPending(false);
      toast(errorDetail(err) ?? 'The message could not be sent.', 'error');
      const drafts = useChatDrafts.getState();
      const untouched =
        !readDraft(sentFrom).trim() &&
        draftPlaybooks(drafts, sentFrom).length === 0 &&
        !drafts.priority[sentFrom] &&
        !useDraftFiles.getState().files[sentFrom]?.length;
      if (fromComposer && untouched) {
        drafts.setDraft(sentFrom, draftText);
        drafts.setPlaybooks(sentFrom, attached);
        if (draftPriority) drafts.setPriority(sentFrom, true);
        pendingFiles.restore(ready);
      } else {
        pendingFiles.settle(ready);
      }
    });
    useReadAloud.getState().stop();
    setPriority(false);
  };

  const lastSettingsId = [...messages].reverse().find((m) => m.card?.type === 'settings')?.id;
  const thread = messages.filter((m) => m.card?.type !== 'settings' || m.id === lastSettingsId);
  const answeredBefore = (idx: number) => {
    const owner = thread[idx]?.runId;
    return thread.slice(idx + 1).some((m) => m.role === 'operator' && m.runId === owner);
  };
  const runById = new Map((runs ?? []).map((r) => [r.id, r]));

  const insertRef = (ref: string) => {
    setText((t) => (t && !t.endsWith(' ') ? `${t} ${ref} ` : `${t}${ref} `));
    inputRef.current?.focus();
  };

  const rows = withCompactions(withKnowledge(threadRows(thread, runs), knowledgeUses), compactionNotes);
  const onlySelectedRun = rows.every((r) => r.kind === 'empty' && r.run.id === runId);
  const empty =
    loaded &&
    messages.length === 0 &&
    !pending &&
    pendingApprovals.length === 0 &&
    (planning || (onlySelectedRun && !(run && !LIVE_RUN.has(run.status))));
  const live = run?.status === 'running' || run?.status === 'paused';
  const lastAssistantId = [...messages].reverse().find((m) => m.role === 'assistant' && m.card?.type !== 'stopped')?.id;
  const latestSettingsId = planning
    ? [...messages].reverse().find((m) => m.runId === runId && m.card?.type === 'settings')?.id
    : undefined;
  const pendingStartId = (() => {
    if (!planning) return undefined;
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i]!;
      if (m.runId !== runId) continue;
      if (m.role === 'operator') return undefined;
      if (m.card?.type === 'start') return m.id;
    }
    return undefined;
  })();
  const keepPlanning = () => inputRef.current?.focus();
  const lastRunMessageId = [...messages].reverse().find((m) => m.runId === runId)?.id;
  const retry = async () => {
    if (!runId) return;
    setRetrying(true);
    stick.current = true;
    try {
      await api.runs.retryPlanning(runId);
      setPending(true);
    } catch (err) {
      toast(errorDetail(err) ?? 'Could not try again.', 'error');
    } finally {
      setRetrying(false);
    }
  };

  const canStop =
    pending &&
    (!runIsLive || chatStatus === 'running') &&
    !text.trim() &&
    !files.length &&
    !playbooks.length &&
    voice.state === 'idle';
  const stopCurrent = () => {
    const lastSent = [...messages].reverse().find((m) => m.role === 'operator' && m.runId === chatRunId);
    stopReply.mutate(replying ?? lastSent?.id, {
      onError: (err) => {
        if (errorStatus(err) === 409) setPending(false);
      },
    });
    inputRef.current?.focus();
  };

  const composer = (
    <>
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
      <input
        ref={assessmentRef}
        type="file"
        multiple
        aria-label="Add assessment files"
        className="hidden"
        onChange={(e) => {
          const picked = Array.from(e.target.files ?? []);
          if (picked.length && sessionId) void addAssessment(picked);
          if (assessmentRef.current) assessmentRef.current.value = '';
        }}
      />
      <ReadAloudBar />
      <Reconnecting link={`chat:${chatRunId}`} />
      {otherLive ? (
        <div className="mb-2 text-center text-[12px] text-faint" data-testid="viewing-older-run">
          You are viewing an earlier run. Messages and run controls go to the live run, {otherLive.name}.
        </div>
      ) : null}
      {queueFailed && !failed ? (
        <div className="mb-2 rounded-xl border border-border bg-panel2">
          <LoadError what="the queued messages" onRetry={reloadQueue} />
        </div>
      ) : null}
      <QueuedMessages
        messages={queued}
        busy={unqueue.isPending ? unqueue.variables.id : sendNow.isPending ? sendNow.variables.id : null}
        collapsed={queueCollapsed}
        onCollapse={(next) => useChatDrafts.getState().setQueueCollapsed(draftKey, next)}
        onRemove={(m) => unqueue.mutate(m)}
        onSendNow={(m) => sendNow.mutate(m)}
      />
      <div ref={composerRef} data-composer className="relative">
        {slashOpen ? (
          <SlashMenu listId={listId} items={slashItems} active={slashActive} onPick={acceptSlash} onHover={setSlashIndex} />
        ) : null}
        <MessageComposer
          value={text}
          onChange={(v) => changeText(v, inputRef.current?.selectionStart ?? v.length)}
          onSubmit={() => void submit()}
          onPasteFiles={addFiles}
          placeholder={
            planning
              ? 'Reply to the planner...'
              : otherLive
                ? 'Steer the live run...'
                : live
                  ? 'Steer the run...'
                  : 'Message the orchestrator...'
          }
          sendDisabled={
            (!text.trim() && !pendingFiles.ready && !playbooks.length) ||
            pendingFiles.uploading ||
            voice.state !== 'idle'
          }
          stop={
            canStop
              ? {
                  label: runIsLive ? 'Stop current step' : 'Stop reply',
                  tip: runIsLive ? 'Stop current step: cancels running commands, the run continues' : 'Stop reply',
                  busy: stopReply.isPending,
                  onStop: stopCurrent,
                }
              : null
          }
          textareaRef={inputRef}
          highlight={priority ? 'orange' : null}
          onKeyDown={onComposerKey}
          textareaProps={{
            'aria-label': 'Message',
            'aria-autocomplete': 'list',
            'aria-controls': slashOpen ? listId : undefined,
            'aria-activedescendant': slashOpen ? `${listId}-${slashActive}` : undefined,
            onSelect: (e) => setCaret(e.currentTarget.selectionStart ?? 0),
          }}
          topSlot={
            files.length > 0 || playbooks.length > 0 || voice.state !== 'idle' ? (
              <>
                <VoiceBar voice={voice} />
                {files.length > 0 || playbooks.length > 0 ? (
                  <div className="flex flex-wrap gap-2 px-1 pb-2 pt-1">
                    {playbooks.map((name) => (
                      <PlaybookChip
                        key={name}
                        name={name}
                        onRemove={() => setPlaybooks(playbooks.filter((p) => p !== name))}
                      />
                    ))}
                    <PendingRows files={files} onRemove={removeFile} />
                  </div>
                ) : null}
              </>
            ) : null
          }
          leftSlot={
            <div ref={menuWrap} className="relative flex-none">
              <button
                ref={menuButton}
                type="button"
                aria-label="Add context"
                aria-haspopup="menu"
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
                  sessionId={sessionId}
                  onUpload={() => fileRef.current?.click()}
                  onAssessment={() => assessmentRef.current?.click()}
                  onInsert={insertRef}
                  onClose={() => setMenuOpen(false)}
                  readAloud={!!speaking}
                />
              ) : null}
            </div>
          }
          rightSlot={
            <>
              <ContextMeter runId={chatRunId} context={context} busy={compacting} onCompact={() => compact(undefined)} />
              {recordable ? (
                <MicButton
                  voice={voice}
                  available={!!hearing?.available && !!sessionId}
                  reason={hearing ? hearing.reason : 'Checking for a transcription model'}
                />
              ) : null}
              {planning ? null : (
                <button
                  type="button"
                  onClick={() => setPriority(!priority)}
                  aria-label="Priority message"
                  aria-pressed={priority}
                  className={cn(
                    'flex h-8 w-8 flex-none items-center justify-center rounded-lg text-sm font-bold transition-colors',
                    priority ? 'bg-orange-500/15 text-orange-400' : 'text-faint hover:bg-elev hover:text-text',
                  )}
                  data-tip="Priority: interrupts the current step"
                >
                  !
                </button>
              )}
            </>
          }
        />
      </div>
      {newRunOpen ? (
        <NewRunDialog open={newRunOpen} onClose={() => setNewRunOpen(false)} sessionId={sessionId} />
      ) : null}
    </>
  );

  return (
    <div
      className="relative flex h-full flex-col"
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      {empty ? (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-auto px-4 py-8 phone-short:justify-start phone-short:py-3">
          <div className="w-full max-w-3xl">
            <h2 className="mb-6 phone-short:mb-3 phone-short:text-[18px] text-center text-[24px] font-semibold leading-tight tracking-[-0.01em] text-text">
              {planning
                ? 'What are you testing?'
                : live
                  ? 'The run is live. Where should it go?'
                  : 'What should the orchestrator do next?'}
            </h2>
            {composer}
            {planning ? (
              <QuickStarts
                onPick={(value) => {
                  setText(value);
                  setCaret(value.length);
                  nextCaret.current = value.length;
                }}
              />
            ) : (
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {(live ? STARTERS_ACTIVE : STARTERS_DONE).map((s) => (
                <button
                  type="button"
                  key={s}
                  className="rounded-full border border-border bg-panel px-3 py-1.5 text-[12.5px] text-muted transition-colors hover:bg-elev hover:text-text"
                  onClick={() => {
                    setText(s);
                    inputRef.current?.focus();
                  }}
                >
                  {s}
                </button>
              ))}
            </div>
            )}
          </div>
        </div>
      ) : (
        <>
          <div ref={attachScroller} onScroll={onScroll} className="min-h-0 flex-1 overflow-auto px-4 pb-4 pt-6 [scrollbar-gutter:stable_both-edges] phone-short:pb-2 phone-short:pt-3">
            <div className="mx-auto flex w-full max-w-3xl flex-col gap-7">
              {failed ? (
                <LoadError what="the earlier messages" onRetry={reload} />
              ) : !loaded && messages.length === 0 ? (
                <div className="flex justify-center py-6" role="status" aria-label="Loading messages">
                  <Spinner />
                </div>
              ) : null}
              {(loaded || messages.length > 0 ? rows : []).map((row) => {
                if (row.kind === 'empty') {
                  const line = loaded ? emptyRunLine(row.run) : null;
                  return (
                    <div key={`empty-${row.run.id}`} className="flex flex-col gap-3">
                      <RunDivider
                        label={runDividerLabel(row.run, row.run.startedAt)}
                        runId={row.run.id}
                        current={row.run.id === runId}
                      />
                      {line ? <div className="text-center text-[12.5px] text-faint">{line}</div> : null}
                      {row.run.id === chatRunId &&
                      LIVE_RUN.has((row.run.id === runId && run ? run : row.run).status) &&
                      !waitingForApproval ? (
                        <div className="flex flex-col gap-4 pt-2" data-run-start={row.run.id}>
                          <div className="text-center">
                            <div className="text-[15px] font-medium text-text">The run is live. Where should it go?</div>
                            <div className="mt-3 flex flex-wrap justify-center gap-2">
                              {STARTERS_ACTIVE.map((s) => (
                                <button
                                  type="button"
                                  key={s}
                                  className="rounded-full border border-border bg-panel px-3 py-1.5 text-[12.5px] text-muted transition-colors hover:bg-elev hover:text-text"
                                  onClick={() => {
                                    setText(s);
                                    inputRef.current?.focus();
                                  }}
                                >
                                  {s}
                                </button>
                              ))}
                            </div>
                          </div>
                          {status ? null : (
                            <Thinking {...liveStatus(events, Date.parse(row.run.startedAt))} />
                          )}
                        </div>
                      ) : null}
                    </div>
                  );
                }
                if (row.kind === 'compaction') {
                  return (
                    <div key={`compaction-${row.note.id}`} className="flex flex-col gap-7">
                      {row.divider ? (
                        <RunDivider
                          label={runDividerLabel(runById.get(row.runId), row.note.ts)}
                          runId={row.runId}
                          current={row.runId === runId}
                        />
                      ) : null}
                      <ChatCompactionRow entry={row.note} />
                    </div>
                  );
                }
                if (row.kind === 'knowledge') {
                  return (
                    <div key={`knowledge-${row.uses[0]!.id}`} className="flex flex-col gap-7">
                      {row.divider ? (
                        <RunDivider
                          label={runDividerLabel(runById.get(row.runId), row.uses[0]!.ts)}
                          runId={row.runId}
                          current={row.runId === runId}
                        />
                      ) : null}
                      <KnowledgeUsed uses={row.uses} />
                    </div>
                  );
                }
                const m = row.message;
                const i = row.index;
                const isQuestion = m.role === 'assistant' && (!!m.options?.length || m.id === waitingOn);
                const answered = isQuestion && answeredBefore(i);
                const inert = m.runId !== chatRunId;
                const closed = answered || inert;
                const isPriority = m.role === 'operator' && m.priority;
                const isUser = m.role === 'operator';
                const usedPlaybooks = isUser ? (m.playbooks ?? []) : [];
                const prev = thread[i - 1];
                const newDay = !prev || new Date(prev.ts).toDateString() !== new Date(m.ts).toDateString();
                const newRun = row.divider;
                const inline = inlineByMessage.get(m.id);
                return (
                  <div key={m.id} className="flex flex-col gap-7" data-msg-id={m.id}>
                    {newRun ? (
                      <RunDivider
                        label={runDividerLabel(runById.get(m.runId), m.ts)}
                        runId={m.runId}
                        current={m.runId === runId}
                      />
                    ) : newDay && !row.opened && dayLabel(m.ts) ? (
                      <div className="text-center text-[11.5px] text-faint">{dayLabel(m.ts)}</div>
                    ) : null}
                    {m.card?.type === 'stopped' ? (
                      <div className="msg-in text-[12.5px] text-faint">{m.text}</div>
                    ) : m.card && m.card.type !== 'retry' ? (
                      <div className="msg-in flex flex-col items-start">
                        {m.card.type === 'settings' ? (
                          <SettingsCard
                            card={m.card}
                            session={session}
                            latest={m.id === latestSettingsId}
                            starting={starting}
                            onStart={() => void startRun()}
                            onKeepPlanning={keepPlanning}
                          />
                        ) : (
                          <StartCard
                            card={m.card as Extract<NonNullable<ChatMessage['card']>, { type: 'start' }>}
                            active={m.id === pendingStartId}
                            starting={starting}
                            onStart={() => void startRun()}
                            onKeepPlanning={keepPlanning}
                          />
                        )}
                      </div>
                    ) : (
                    <div
                      className={cn(
                        'msg-in group relative flex flex-col',
                        isUser ? 'items-end' : 'items-start',
                        flash === m.id && 'q-flash',
                      )}
                    >
                      {isPriority || usedPlaybooks.length > 0 || (isQuestion && !closed) ? (
                        <div className="mb-1.5 flex items-center gap-2">
                          {usedPlaybooks.length > 0 ? (
                            <span className="text-[11px] text-faint">
                              {usedPlaybooks.length === 1 ? 'Playbook' : 'Playbooks'}: {usedPlaybooks.join(', ')}
                            </span>
                          ) : null}
                          {isPriority ? (
                            <span className="rounded-full bg-orange-500/15 px-2 py-0.5 text-[11px] font-medium text-orange-400">
                              Priority
                            </span>
                          ) : null}
                          {isQuestion && !closed ? (
                            <span className="rounded-full bg-accent-dim px-2 py-0.5 text-[11px] font-medium text-accent">
                              Needs your answer
                            </span>
                          ) : null}
                        </div>
                      ) : null}
                      {m.attachments?.length ? (
                        <MessageAttachments
                          attachments={m.attachments}
                          mine={isUser}
                          hidden={inline?.hidden}
                          onOpen={setViewing}
                        />
                      ) : null}
                      {m.text ? (
                        <div
                          className={cn(
                            isUser
                              ? 'max-w-[85%] rounded-[20px] bg-elev px-4 py-2.5 text-[14px] leading-[1.55] text-text'
                              : 'w-full text-text',
                            isPriority && 'ring-1 ring-orange-500/50',
                          )}
                        >
                          {isUser ? (
                            <div className="whitespace-pre-wrap break-words">{m.text}</div>
                          ) : (
                            <Markdown className="md-chat" images={inline?.images}>{m.text}</Markdown>
                          )}
                        </div>
                      ) : null}
                      {m.card?.type === 'retry' && planning && m.id === lastRunMessageId ? (
                        <div className="mt-3 flex flex-wrap gap-2">
                          <button type="button" className="btn" onClick={() => revealPanel('settings')}>
                            Open Session settings
                          </button>
                          <button type="button" className="btn pri" disabled={retrying} onClick={() => void retry()}>
                            Try again
                          </button>
                        </div>
                      ) : null}
                      {m.options?.length ? (
                        <div className="mt-3 flex flex-wrap gap-2">
                          {m.options.map((opt) => (
                            <button
                              type="button"
                              key={opt}
                              disabled={closed}
                              onClick={() => void submit(opt)}
                              className={cn(
                                'rounded-full border px-3.5 py-1.5 text-[13px] font-medium transition-colors',
                                closed
                                  ? 'cursor-default border-border text-faint'
                                  : 'border-border bg-panel text-text hover:border-accent hover:bg-accent-dim',
                              )}
                            >
                              {opt}
                            </button>
                          ))}
                        </div>
                      ) : null}
                      <div
                        className={cn(
                          'flex items-center gap-1.5 transition-opacity',
                          isUser ? 'right-0 flex-row-reverse' : 'left-0 flex-row',
                          m.id === lastAssistantId && !pending
                            ? 'mt-1 opacity-100'
                            : 'absolute top-full z-10 opacity-0 focus-within:opacity-100 group-hover:opacity-100 phone:static phone:mt-1 phone:opacity-100',
                        )}
                      >
                        <CopyButton text={m.text} />
                        {!isUser && m.text.trim() && speaking ? (
                          <SpeakButton messageId={m.id} available={speaking.available} reason={speaking.reason} />
                        ) : null}
                        <span className="text-[11px] text-faint">{formatStamp(m.ts)}</span>
                      </div>
                    </div>
                    )}
                  </div>
                );
              })}
              {sessionId
                ? pendingApprovals.map((ev) => (
                    <ApprovalPromptCard
                      key={ev.id}
                      sessionId={sessionId}
                      event={ev}
                      flashed={approvalFlash === ev.id}
                    />
                  ))
                : null}
              {status && !waitingForApproval ? <Thinking label={status.label} detail={status.detail} /> : null}
            </div>
          </div>
          <div className="relative flex-none px-4 pb-4 pt-1 phone-short:pb-2">
            {!atBottom ? (
              <button
                type="button"
                aria-label="Jump to latest"
                className="absolute -top-10 left-1/2 grid h-8 w-8 -translate-x-1/2 place-items-center rounded-full border border-border bg-panel text-muted shadow-lg transition-colors hover:text-text"
                onClick={() => {
                  stick.current = true;
                  toBottom(true);
                }}
              >
                <Icon name="chevronDown" size={16} />
              </button>
            ) : null}
            <div className="mx-auto w-full max-w-3xl">{composer}</div>
          </div>
        </>
      )}
      <ReplyAnnouncer reply={liveReply} />
      <QueueAnnouncer key={chatRunId} count={queued.length} />
      <Lightbox att={viewing} onClose={() => setViewing(null)} />
      {dragOver ? (
        <div className="pointer-events-none absolute inset-2 z-30 grid place-items-center rounded-2xl border-2 border-dashed border-accent bg-accent-dim/80">
          <div className="text-[14px] font-medium text-text">Drop files to attach</div>
        </div>
      ) : null}
    </div>
  );
}
