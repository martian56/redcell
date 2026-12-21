import { cn } from '@/lib/cn';
import { useApi } from '@/lib/api';
import { Icon } from '@/components/ui/Icon';
import { useReadAloud } from '@/store/readAloud';

export function SpeakButton({
  messageId,
  available,
  reason,
}: {
  messageId: string;
  available: boolean;
  reason?: string;
}) {
  const api = useApi();
  const status = useReadAloud((s) => (s.current?.id === messageId ? s.current.status : null));
  const waiting = useReadAloud((s) => s.blocked?.id === messageId);
  const toggle = useReadAloud((s) => s.toggle);
  const active = status !== null || waiting;
  const label = waiting
    ? 'Tap to enable sound'
    : status === 'playing'
      ? 'Stop reading aloud'
      : status === 'loading'
        ? 'Stop loading the audio'
        : 'Read aloud';
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      aria-busy={status === 'loading'}
      disabled={!available}
      data-tip={available ? label : reason || 'Reading aloud needs a speech model'}
      className={cn(
        'flex h-6 w-6 items-center justify-center rounded transition-colors disabled:cursor-not-allowed disabled:opacity-40',
        active ? 'text-accent' : 'text-faint hover:bg-elev hover:text-text',
        status === 'loading' && 'animate-pulse',
      )}
      onClick={() => toggle({ id: messageId, load: () => api.chat.speech(messageId) })}
    >
      <Icon name="speaker" className="h-3.5 w-3.5" />
    </button>
  );
}
