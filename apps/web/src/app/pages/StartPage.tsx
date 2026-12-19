import { useId, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useCreateDraftSession } from '@/features/hooks';
import { MessageComposer } from '@/components/ui/MessageComposer';
import { SlashMenu, type ChatCommand } from '@/components/ui/SlashMenu';
import { toast } from '@/components/ui/toast';
import { errorDetail } from '@/lib/errors';
import { filterSlashItems, removeToken, slashToken } from '@/lib/slashCommands';
import { PLANNING_KIND, useWorkspace } from '@/store/workspace';
import { QuickStarts } from '../panels/ChatPanel';

export function StartPage() {
  const nav = useNavigate();
  const create = useCreateDraftSession();
  const freshLayout = useWorkspace((s) => s.freshLayout);
  const revealPanel = useWorkspace((s) => s.revealPanel);
  const [text, setText] = useState('');
  const [caret, setCaret] = useState(0);
  const [slashIndex, setSlashIndex] = useState(0);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const listId = useId();

  const open = async (message: string, settings: boolean) => {
    if (create.isPending) return;
    try {
      const session = await create.mutateAsync(message ? { text: message } : {});
      freshLayout(PLANNING_KIND);
      if (settings) revealPanel('settings');
      nav(`/sessions/${session.id}`);
    } catch (err) {
      toast(errorDetail(err) ?? 'The session could not be created.', 'error');
    }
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
    if (!value) return;
    if (value === '/settings') return void open('', true);
    void open(value, false);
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
    <div className="flex h-full min-h-full flex-col items-center justify-center px-4 py-8">
      <div className="w-full max-w-3xl">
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
            placeholder="What are you testing?"
            sendDisabled={!text.trim() || create.isPending}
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
        <QuickStarts
          onPick={(value) => {
            setText(value);
            setCaret(value.length);
            requestAnimationFrame(() => {
              const el = inputRef.current;
              if (!el) return;
              el.focus();
              el.setSelectionRange(value.length, value.length);
            });
          }}
        />
      </div>
    </div>
  );
}
