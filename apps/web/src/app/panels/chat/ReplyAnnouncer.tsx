import type { ChatMessage } from '@redcell/api-client';
import { plainText } from '@/lib/plainText';

export function ReplyAnnouncer({ reply }: { reply: ChatMessage | null }) {
  return (
    <div className="sr-only" aria-live="polite" data-testid="reply-announcer">
      {reply ? <p key={reply.id}>{plainText(reply.text)}</p> : null}
    </div>
  );
}
