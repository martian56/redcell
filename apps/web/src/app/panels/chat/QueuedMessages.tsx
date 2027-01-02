import type { ChatMessage } from '@redcell/api-client';
import { Icon } from '@/components/ui/Icon';

function firstLine(m: ChatMessage): string {
  const line = m.text.trim().split('\n')[0]?.trim();
  if (line) return line;
  const names = m.attachments?.length ? m.attachments.map((a) => a.filename) : (m.playbooks ?? []);
  return names.join(', ') || 'Message';
}

export function QueuedMessages({
  messages,
  removing,
  onRemove,
}: {
  messages: ChatMessage[];
  removing: string | null;
  onRemove: (m: ChatMessage) => void;
}) {
  if (!messages.length) return null;
  return (
    <section aria-label="Queued messages" className="mb-2 rounded-xl border border-border bg-panel2 py-1.5 pl-3 pr-1.5">
      <h3 className="text-[11.5px] font-medium text-faint">Queued</h3>
      <ol className="max-h-32 overflow-y-auto">
        {messages.map((m) => {
          const line = firstLine(m);
          return (
            <li key={m.id} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-[13px] text-muted">{line}</span>
              <button
                type="button"
                aria-label={`Remove from queue: ${line}`}
                data-tip="Remove from queue"
                aria-busy={removing === m.id}
                disabled={removing === m.id}
                className="grid h-7 w-7 flex-none place-items-center rounded-md text-faint transition-colors hover:bg-elev hover:text-text disabled:opacity-50 phone:h-[var(--rc-tap-min)] phone:w-[var(--rc-tap-min)]"
                onClick={() => onRemove(m)}
              >
                <Icon name="close" size={12} />
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
