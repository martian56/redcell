import { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/cn';
import { useApi } from '@/lib/api';
import { errorDetail } from '@/lib/errors';
import { Icon } from '@/components/ui/Icon';
import { toast } from '@/components/ui/toast';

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
  const [state, setState] = useState<'idle' | 'loading' | 'playing'>('idle');
  const audio = useRef<HTMLAudioElement | null>(null);
  const url = useRef<string | null>(null);

  const reset = () => {
    audio.current?.pause();
    audio.current = null;
    if (url.current) URL.revokeObjectURL(url.current);
    url.current = null;
    setState('idle');
  };

  useEffect(() => () => {
    audio.current?.pause();
    if (url.current) URL.revokeObjectURL(url.current);
  }, []);

  const play = async () => {
    if (state === 'playing') return reset();
    if (state === 'loading') return;
    setState('loading');
    try {
      const blob = await api.chat.speech(messageId);
      url.current = URL.createObjectURL(blob);
      const el = new Audio(url.current);
      audio.current = el;
      el.onended = reset;
      await el.play();
      setState('playing');
    } catch (err) {
      reset();
      toast(errorDetail(err) ?? 'The message could not be read aloud.', 'error');
    }
  };

  const label = state === 'playing' ? 'Stop reading aloud' : 'Read aloud';
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={state === 'playing'}
      disabled={!available || state === 'loading'}
      data-tip={available ? label : reason || 'Reading aloud needs a speech model'}
      className={cn(
        'flex h-6 w-6 items-center justify-center rounded transition-colors disabled:cursor-not-allowed disabled:opacity-40',
        state === 'playing' ? 'text-accent' : 'text-faint hover:bg-elev hover:text-text',
      )}
      onClick={() => void play()}
    >
      <Icon name="speaker" className="h-3.5 w-3.5" />
    </button>
  );
}
