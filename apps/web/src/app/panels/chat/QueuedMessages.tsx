import { useId, useRef } from 'react';
import type { ChatMessage } from '@redcell/api-client';
import { Icon } from '@/components/ui/Icon';

function firstLine(m: ChatMessage): string {
  const line = m.text.trim().split('\n')[0]?.trim();
  if (line) return line;
  const names = m.attachments?.length ? m.attachments.map((a) => a.filename) : (m.playbooks ?? []);
  return names.join(', ') || 'Message';
}

function queueCount(n: number): string {
  if (!n) return 'No messages queued';
  return n === 1 ? '1 message queued' : `${n} messages queued`;
}

export function QueueAnnouncer({ count }: { count: number }) {
  const used = useRef(false);
  if (count) used.current = true;
  return (
    <div className="sr-only" aria-live="polite" data-testid="queue-announcer">
      {used.current ? queueCount(count) : null}
    </div>
  );
}

export function QueuedMessages({
  messages,
  busy,
  collapsed,
  onCollapse,
  onRemove,
  onSendNow,
}: {
  messages: ChatMessage[];
  busy: string | null;
  collapsed: boolean;
  onCollapse: (collapsed: boolean) => void;
  onRemove: (m: ChatMessage) => void;
  onSendNow: (m: ChatMessage) => void;
}) {
  const listId = useId();
  if (!messages.length) return null;
  return (
    <section aria-label="Queued messages" className="mb-2 rounded-xl border border-border bg-panel2 py-1 pl-3 pr-1.5">
      <button
        type="button"
        aria-expanded={!collapsed}
        aria-controls={collapsed ? undefined : listId}
        className="flex h-7 w-full items-center gap-1.5 text-[11.5px] font-medium text-faint transition-colors hover:text-text phone:h-[var(--rc-tap-min)]"
        onClick={() => onCollapse(!collapsed)}
      >
        <Icon name={collapsed ? 'chevronRight' : 'chevronDown'} size={12} />
        Queued {messages.length}
      </button>
      {collapsed ? null : (
      <ol id={listId} className="max-h-32 overflow-y-auto">
        {messages.map((m) => {
          const line = firstLine(m);
          return (
            <li key={m.id} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-[13px] text-muted">{line}</span>
              <button
                type="button"
                aria-label={`Send now: ${line}`}
                data-tip="Stop the current reply and send this next"
                disabled={busy === m.id}
                className="h-7 flex-none rounded-md px-2 text-[12px] text-muted transition-colors hover:bg-elev hover:text-text disabled:opacity-50 phone:h-[var(--rc-tap-min)]"
                onClick={() => onSendNow(m)}
              >
                Send now
              </button>
              <button
                type="button"
                aria-label={`Remove from queue: ${line}`}
                data-tip="Remove from queue"
                aria-busy={busy === m.id}
                disabled={busy === m.id}
                className="grid h-7 w-7 flex-none place-items-center rounded-md text-faint transition-colors hover:bg-elev hover:text-text disabled:opacity-50 phone:h-[var(--rc-tap-min)] phone:w-[var(--rc-tap-min)]"
                onClick={() => onRemove(m)}
              >
                <Icon name="close" size={12} />
              </button>
            </li>
          );
        })}
      </ol>
      )}
    </section>
  );
}
