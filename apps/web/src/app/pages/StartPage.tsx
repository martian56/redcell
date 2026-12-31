import { useCallback, useEffect, useId, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import type { DragEvent } from 'react';
import type { Session } from '@redcell/api-client';
import { useCreateDraftSession } from '@/features/hooks';
import { useApi } from '@/lib/api';
import { Icon } from '@/components/ui/Icon';
import { MessageComposer } from '@/components/ui/MessageComposer';
import { SlashMenu, type ChatCommand } from '@/components/ui/SlashMenu';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { filterSlashItems, removeToken, slashToken } from '@/lib/slashCommands';
import { readDraft, useChatDrafts } from '@/store/chatDrafts';
import { PLANNING_KIND, useWorkspace } from '@/store/workspace';
import { QuickStarts } from '../panels/ChatPanel';
import { PendingRows } from '../panels/chat/Attachments';
import { usePendingFiles } from '../panels/chat/pending';
import { START_PLACEHOLDER, StartHead } from './StartWelcome';

const DRAFT_KEY = 'new-session';

export function StartPage() {
  const nav = useNavigate();
  const create = useCreateDraftSession();
  const openSession = useWorkspace((s) => s.openSession);
  const freshLayout = useWorkspace((s) => s.freshLayout);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const [text, setText] = useState(() => readDraft(DRAFT_KEY));
  const [caret, setCaret] = useState(0);
  const [slashIndex, setSlashIndex] = useState(0);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const listId = useId();
  const api = useApi();
  const draft = useRef<Promise<Session> | null>(null);
  const kept = useRef(false);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  const ensureDraft = useCallback(() => {
    draft.current ??= api.sessions.createDraft({});
    draft.current.catch(() => {
      draft.current = null;
    });
    return draft.current;
  }, [api]);

  const upload = useCallback(
    async (file: File) => {
      const session = await ensureDraft();
      return api.files.attach(session.id, file, file.name);
    },
    [api, ensureDraft],
  );
  const discard = useCallback((fileId: string) => api.files.remove(fileId), [api]);
  const pending = usePendingFiles(upload, discard);

  useEffect(
    () => () => {
      const made = draft.current;
      if (made && !kept.current) {
        void made.then((session) => api.sessions.remove(session.id)).catch(() => undefined);
      }
    },
    [api],
  );

  useEffect(() => {
    useChatDrafts.getState().setDraft(DRAFT_KEY, text);
  }, [text]);

  const land = (session: Session, settings: boolean, sent: string) => {
    kept.current = true;
    if (readDraft(DRAFT_KEY) === sent) useChatDrafts.getState().setDraft(DRAFT_KEY, '');
    openSession(session.id, { fresh: true });
    freshLayout(PLANNING_KIND);
    if (settings) revealPanel('settings');
    nav(`/sessions/${session.id}`);
  };

  const open = async (message: string, settings: boolean) => {
    if (create.isPending || busy) return;
    const sent = readDraft(DRAFT_KEY);
    if (draft.current) {
      setBusy(true);
      const ready = pending.take();
      try {
        const session = await draft.current;
        if (message || ready.length) {
          await api.chat.send(session.activeRunId ?? '', message, {
            ...(ready.length ? { attachments: ready.map((f) => f.att!) } : {}),
          });
        }
        pending.settle(ready);
        land(session, settings, sent);
      } catch (err) {
        pending.restore(ready);
        toast(errorDetail(err) ?? 'The message could not be sent.', 'error');
      } finally {
        setBusy(false);
      }
      return;
    }
    try {
      const session = await create.mutateAsync(message ? { text: message } : {});
      land(session, settings, sent);
    } catch (err) {
      toast(errorDetail(err) ?? 'The session could not be created.', 'error');
    }
  };

  const onDragOver = (e: DragEvent) => {
    if (!Array.from(e.dataTransfer.types).includes('Files')) return;
    e.preventDefault();
    setDragOver(true);
  };

  const commands: ChatCommand[] = [
    {
      id: 'command:settings',
      name: 'settings',
      description: 'Fill in the session settings yourself',
      group: 'Commands',
      run: () => void open('', true),
      leavesComposer: true,
    },
  ];

  const token = slashToken(text, caret);
  const items = token && token.start !== dismissed ? filterSlashItems(commands, token.query) : [];
  const slashOpen = items.length > 0;
  const active = Math.min(slashIndex, Math.max(items.length - 1, 0));

  const pick = (item: ChatCommand) => {
    if (token) setText(removeToken(text, token));
    item.run();
  };

  const submit = () => {
    const value = text.trim();
    if (pending.uploading) return;
    if (!value && !pending.ready) return;
    if (value === '/settings') return void open('', true);
    void open(value, false);
  };

  const pickStart = (value: string) => {
    setText(value);
    setCaret(value.length);
    requestAnimationFrame(() => {
      const el = inputRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(value.length, value.length);
    });
  };

  const onKeyDown = (e: ReactKeyboardEvent<HTMLTextAreaElement>) => {
    if (!slashOpen || !token) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      setSlashIndex((active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length);
    } else if ((e.key === 'Enter' && !e.shiftKey) || e.key === 'Tab') {
      e.preventDefault();
      const item = items[active];
      if (item) pick(item);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      setDismissed(token.start);
    }
  };

  return (
    <div
      className="relative flex h-full min-h-full flex-col items-center justify-center px-4 py-8"
      onDragOver={onDragOver}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        pending.add(Array.from(e.dataTransfer.files));
      }}
    >
      <input
        ref={fileRef}
        type="file"
        multiple
        aria-label="Choose images or files"
        className="hidden"
        onChange={(e) => {
          pending.add(Array.from(e.target.files ?? []));
          if (fileRef.current) fileRef.current.value = '';
        }}
      />
      <div className="w-full max-w-3xl">
        <StartHead leaving={busy || create.isPending} />
        <div className="relative">
          {slashOpen ? (
            <SlashMenu listId={listId} items={items} active={active} onPick={pick} onHover={setSlashIndex} />
          ) : null}
          <MessageComposer
            value={text}
            onChange={(v) => {
              setText(v);
              setCaret(inputRef.current?.selectionStart ?? v.length);
              setDismissed(null);
            }}
            onSubmit={submit}
            onPasteFiles={pending.add}
            placeholder={START_PLACEHOLDER}
            sendDisabled={(!text.trim() && !pending.ready) || pending.uploading || create.isPending || busy}
            topSlot={
              pending.files.length ? (
                <div className="flex flex-wrap gap-2 px-1 pb-2 pt-1">
                  <PendingRows files={pending.files} onRemove={pending.remove} />
                </div>
              ) : null
            }
            leftSlot={
              <button
                type="button"
                aria-label="Add image or file"
                data-tip="Add image or file"
                className="flex h-8 w-8 flex-none items-center justify-center rounded-lg text-muted transition-colors hover:bg-elev hover:text-text"
                onClick={() => fileRef.current?.click()}
              >
                <Icon name="plus" size={16} />
              </button>
            }
            textareaRef={inputRef}
            autoFocus
            onKeyDown={onKeyDown}
            textareaProps={{
              'aria-label': 'What are you testing?',
              'aria-autocomplete': 'list',
              'aria-controls': slashOpen ? listId : undefined,
              onSelect: (e) => setCaret(e.currentTarget.selectionStart ?? 0),
            }}
          />
        </div>
        <QuickStarts onPick={pickStart} />
      </div>
      {dragOver ? (
        <div className="pointer-events-none absolute inset-2 z-30 grid place-items-center rounded-2xl border-2 border-dashed border-accent bg-accent-dim/80">
          <div className="text-[14px] font-medium text-text">Drop files to attach</div>
        </div>
      ) : null}
    </div>
  );
}
